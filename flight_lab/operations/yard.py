"""Drydock exercises with versioned quotes, loan receipts and consent."""
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache

from .base import Card, Operation
from ..hulls import LOADOUT_PRESETS, load_hull
from ..systems import bridge_class_for_hull


@dataclass(frozen=True)
class Entry:
    family: str
    variant: str
    mount: str
    source: str
    credits: int = 0
    space: int = 1
    licence: str = ""
    reputation: int = 0
    exclusive: bool = False
    effect: str = "conventional"
    role: str = "tactical"

    @property
    def label(self):
        return f"{self.family} · {self.variant}"


CATALOG = {
    "pdc": Entry("PDC", "Standard", "pd_turrets", "ceres_combine", 18),
    "winch": Entry("Winch", "Industrial", "tether_winch", "tycho_union", 16, role="engineering"),
    "loan": Entry("PDC", "Yard loan", "pd_turrets", "tycho_union", 12),
    "certified": Entry("PDC", "Certified", "pd_turrets", "ceres_combine", 24, reputation=5),
    "recovered": Entry("PDC", "Certificate pending", "pd_turrets", "pallas_syndicate",
                       licence="coalition_certificate"),
    "exclusive": Entry("PDC", "Fleet commission", "pd_turrets", "coalition_navy", 28,
                       licence="coalition_certificate", exclusive=True),
    "rocket": Entry("Rocket", "Unguided", "yard_rocket", "tycho_union"),
    "rocket_guided": Entry("Rocket", "Guided", "yard_rocket", "tycho_union", licence="guided_review"),
    "missile": Entry("Missile", "Standard", "yard_missile", "ceres_combine"),
    "missile_guided": Entry("Missile", "Guided", "yard_missile", "ceres_combine",
                           licence="guided_review"),
    "missile_smart": Entry("Missile", "Smart", "yard_missile", "coalition_navy",
                          licence="factory_delegation"),
    "missile_specialist": Entry("Missile", "Specialist", "yard_missile", "coalition_navy",
                               licence="specialist_offer", effect="restricted"),
    "torpedo": Entry("Torpedo", "Standard", "torpedo_tubes", "coalition_navy", space=2),
    "torpedo_guided": Entry("Torpedo", "Guided", "torpedo_tubes", "coalition_navy",
                           space=2, licence="guided_review"),
    "torpedo_smart": Entry("Torpedo", "Smart", "torpedo_tubes", "coalition_navy",
                          space=2, licence="factory_delegation"),
    "torpedo_specialist": Entry("Torpedo", "Specialist", "torpedo_tubes", "coalition_navy",
                               space=2, licence="specialist_offer", effect="restricted"),
    "rail_fixed": Entry("Rail", "Fixed", "railguns", "ceres_combine"),
    "rail_gimbal": Entry("Rail", "Tracking-gimbal", "yard_gimbal", "coalition_navy"),
}

# Survey-only fittings on the yard's fictional demonstration stands. Existing
# ship capability and outfitting are read separately from the hull manifests.
TRIAL_MOUNTS = {
    "yard_rocket": frozenset({"corvette_escort", "morrigan_patrol"}),
    "yard_missile": frozenset({"bastion_gunship", "lab_courier"}),
    "yard_gimbal": frozenset({"bastion_gunship"}),
}
SOURCE_NAMES = {
    "ceres_combine": "Ceres Combine",
    "coalition_navy": "Coalition Navy",
    "pallas_syndicate": "Pallas Syndicate",
    "tycho_union": "Tycho Union",
}


def hull_eligible(hull, key):
    entry = CATALOG[key]
    if entry.mount in TRIAL_MOUNTS:
        return hull["hull_id"] in TRIAL_MOUNTS[entry.mount]
    return hull["hardpoints"].get(entry.mount, 0) > 0


def migrate_preset(hull, preset):
    """Copy identity into an inspection record the yard can safely display."""
    known = LOADOUT_PRESETS.get(preset)
    required = known.get("requires_hardpoint") if known else None
    min_count = int(known.get("requires_min_count", 1)) if known else 1
    if known is None:
        status = "Unrecognised · retain for review"
    elif required and int(hull["hardpoints"].get(required, 0)) < min_count:
        status = "Incompatible hull · retain for review"
    else:
        status = "Recognised"
    return {"id": f"legacy/{hull['hull_id']}/{preset}", "preset": preset, "status": status}


def inventory_item(item_id, key, *, loan=False, expires=None, location="yard"):
    source = CATALOG[key].source
    return {"id": item_id, "key": key, "condition": "Inspected",
            "source": source, "location": location, "loan": loan, "expires": expires}


def fitting_refusal(hull, ledger, item, tick):
    key = item["key"]
    if not hull_eligible(hull, key):
        return "incompatible_hull"
    entry = CATALOG[key]
    if ledger["space"] < entry.space:
        return "insufficient_storage"
    if item["location"] not in ("yard", "locker"):
        return "unavailable_stock"
    if item["expires"] is not None and item["expires"] <= tick:
        return "offer_expired"
    if entry.exclusive and ledger["sponsor"] != entry.source:
        return "faction_exclusive"
    if entry.licence and entry.licence not in ledger["licences"]:
        return "licence_required"
    if entry.reputation > ledger["reputation"].get(entry.source, 0):
        return "reputation_required"
    if ledger["credits"] < entry.credits:
        return "insufficient_credits"
    if not ledger["open"]:
        return "yard_closed"
    return None


REFUSALS = {
    "incompatible_hull": "This hull has no matching mount.",
    "insufficient_storage": "There is insufficient exercise storage.",
    "unavailable_stock": "That inventory record is no longer available.",
    "offer_expired": "The yard offer has expired.",
    "faction_exclusive": "This item requires a Coalition Navy commission.",
    "licence_required": "Ownership is recorded. The fitting licence is missing.",
    "reputation_required": "The supplier requires more standing.",
    "insufficient_credits": "The yard account cannot cover the quoted credits.",
    "yard_closed": "The exercise yard has closed the order.",
}


class DrydockFitting(Operation):
    steps = 4
    offers = ("winch", "recovered", "loan", "certified", "exclusive")

    def __init__(self, world):
        super().__init__(world)
        self.preset = None
        self.quote = None
        self.fit = None
        items = {key: inventory_item(f"FY-{i:02}", key, loan=key == "loan",
                                     location="locker" if key == "recovered" else "yard")
                 for i, key in enumerate(self.offers, 1)}
        self.ledger = {"credits": 36, "space": 2, "reputation": {"ceres_combine": 5},
                       "sponsor": "tycho_union", "licences": [], "stock": items,
                       "open": True, "revision": 0}
        self.results = {"receipts": []}
        self.note(world, "Drydock account opened · 36 yard credits.")

    def metrics(self, world, ship):
        fit = self.fit or self.preset
        metrics = [("Hull", ship.systems.hull_id), ("Yard credits", self.ledger["credits"]),
                   ("Current record", fit["id"] if fit else "—")]
        if self.quote:
            item = self.ledger["stock"][self.quote["key"]]
            entry = CATALOG[item["key"]]
            metrics += [("Proposed item", f"{item['id']} · {entry.label}"),
                        ("Provenance", SOURCE_NAMES[entry.source]), ("Quote", f"{entry.credits} credits")]
        elif self.preset:
            metrics += [("Legacy preset", self.preset["preset"]), ("Legacy status", self.preset["status"])]
        return metrics

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Import the manifest", "Review the active hull’s saved preset.",
                        "The yard preserves the preset identity and displays its eligibility.",
                        (("import_preset", "Read saved preset"),), "engineering")
        if self.index == 2 and self.quote:
            item = self.ledger["stock"][self.quote["key"]]
            reason = fitting_refusal(ship.base_hull, self.ledger, item, world.tick)
            if reason is None and self.quote["revision"] != self.ledger["revision"]:
                reason = "unavailable_stock"
            cost_note = "Receive the deposit back on return." if item["loan"] else "Accept the quoted purchase price."
            detail = f"{item['condition']} · {CATALOG[item['key']].role.title()} watch."
            options = (("cancel_quote", "Back to catalogue"),)
            if reason is None:
                options += (("confirm_quote", "Confirm quote"),)
            return Card("Quote review", REFUSALS[reason] if reason else cost_note,
                        f"{detail} Confirmation rechecks the current terms.", options, "engineering")
        if self.index == 2:
            return Card("Compare fittings", "Preview equipment and compare it with the active preset.",
                        "The yard checks mounting eligibility before taking a fee.",
                        tuple((f"quote_{key}", f"Preview {CATALOG[key].label}") for key in self.offers),
                        "engineering")
        if self.index == 3:
            return Card("Board the trial ship", "Compare the yard receipt with the trial manifest.",
                        "The trial manifest has the same inventory ID as the yard’s receipt.",
                        (("inspect_fit", "Verify trial manifest"),), "helm")
        loan = self.fit["loan"]
        return Card("Settle the order", "Return the yard loan." if loan else "Register the purchased record.",
                    "A receipt records inventory custody and the final balance.",
                    (("return_loan", "Return loan and release deposit"),) if loan else
                    (("register_fit", "Register purchase"),), "engineering")

    def choose(self, world, ship, action, events):
        if action == "import_preset":
            self.preset = migrate_preset(ship.base_hull, ship.systems.loadout_id)
            self.advance(world, f"Legacy record imported · {self.preset['status']}.")
        elif action.startswith("quote_"):
            key = action.removeprefix("quote_")
            self.quote = {"key": key, "revision": self.ledger["revision"]}
        elif action == "cancel_quote":
            self.quote = None
            self.note(world, "Quote closed. Account balance unchanged.")
        elif action == "confirm_quote":
            item = self.ledger["stock"][self.quote["key"]]
            error = fitting_refusal(ship.base_hull, self.ledger, item, world.tick)
            if error:
                return error
            if self.quote["revision"] != self.ledger["revision"]:
                return "stale_quote"
            entry = CATALOG[item["key"]]
            self.ledger["credits"] -= entry.credits
            self.ledger["space"] -= entry.space
            self.ledger["revision"] += 1
            item["location"] = "trial_ship"
            self.fit = deepcopy(item)
            self.quote = None
            self.results["receipts"].append({"id": item["id"], "debit": entry.credits})
            self.advance(world, f"{entry.label} issued under record {item['id']}.")
        elif action == "inspect_fit":
            self.advance(world, f"Trial manifest confirms {self.fit['id']}.")
        else:
            item = self.ledger["stock"][self.fit["key"]]
            entry = CATALOG[item["key"]]
            if item["location"] != "trial_ship":
                return "already_settled"
            returned = action == "return_loan"
            refund = entry.credits if returned else 0
            item["location"] = "returned" if returned else "registered"
            self.fit = None if returned else deepcopy(item)
            self.ledger["credits"] += refund
            if returned:
                self.ledger["space"] += entry.space
            self.ledger["revision"] += 1
            self.ledger["open"] = False
            self.results["receipts"].append({"id": item["id"], "credit": refund,
                                             "location": item["location"]})
            self.results["credits"] = self.ledger["credits"]
            self.finish(world, "ORDER_SETTLED", f"{item['id']} {item['location']} · {self.ledger['credits']} credits.")


class FamilyTrials(Operation):
    steps = 3
    trial_hulls = {"rocket": "corvette_escort", "missile": "bastion_gunship", "torpedo": "lab_courier"}

    def __init__(self, world):
        super().__init__(world)
        self.stock = {key: inventory_item(f"FG-{i:02}", key, loan=True)
                      for i, key in enumerate(self.trial_hulls, 1)}
        self.loan = None
        self.results = {"receipts": [], "returned": []}
        self.note(world, "Trial yard opened. Loan stock belongs to its issuing faction.")

    def describe(self, world, ship):
        if self.index == 1 and self.loan is None:
            choices = tuple((f"inspect_{key}", f"Inspect {CATALOG[key].family} card")
                            for key, item in self.stock.items() if item["location"] == "yard")
            return Card("Compare loan stock", "Each case has a family, assigned hull and unique stock number.",
                        "The colour and family label are independent of the loan agreement.", choices)
        if self.index == 1:
            key = self.loan
            here = hull_eligible(ship.base_hull, key)
            return Card("Review the offer", "Compatible with the home hull." if here else
                        "The home hull lacks a matching demonstration mount. Use the assigned trial stand.",
                        "The issue receipt identifies the yard stand and required storage.",
                        (("issue_loan", "Accept assignment"), ("back", "Back to catalogue")))
        if self.index == 2:
            return Card("Reconcile manifest", "Read the trial stand receipt and verify the family on loan.",
                        "Choose the matching family badge. Inspection keeps the loan intact.",
                        tuple((f"match_{key}", CATALOG[key].family) for key in self.stock))
        return Card("Return to yard", "Return this stock number before inspecting another family.",
                    "The issued, inspected and returned receipts must all carry the same stock number.",
                    (("return_loan", "Return the named case"),), "engineering")

    def metrics(self, world, ship):
        metrics = [("Returned", f"{len(self.results['returned'])} / {len(self.stock)}")]
        if self.loan:
            item = self.stock[self.loan]
            entry = CATALOG[self.loan]
            metrics += [("Case", f"{item['id']} · {entry.label}"), ("Trial hull", self.trial_hulls[self.loan]),
                        ("Custody", item["location"].replace("_", " ").title()),
                        ("Storage", f"{entry.space} yard slots"), ("Issuer", SOURCE_NAMES[entry.source])]
        return metrics

    def choose(self, world, ship, action, events):
        if action.startswith("inspect_"):
            self.loan = action.removeprefix("inspect_")
            return None
        if action == "back":
            self.loan = None
            return None
        item = self.stock[self.loan]
        item_id = item["id"]
        if action == "issue_loan":
            hull = self.trial_hulls[self.loan]
            if not hull_eligible(load_hull(hull), self.loan):
                return "incompatible_hull"
            if item["location"] != "yard":
                return "unavailable_stock"
            item["location"] = "trial_stand"
            self.results["receipts"].append({"id": item_id, "status": "Issued", "hull": hull})
            self.advance(world, f"{item_id} assigned to the {hull} stand.")
        elif action.startswith("match_"):
            if action.removeprefix("match_") != self.loan:
                return "family_mismatch"
            self.results["receipts"].append({"id": item_id, "status": "Inspected"})
            self.advance(world, f"Instructor receipt confirmed for {item_id}.")
        else:
            if item["location"] != "trial_stand":
                return "already_returned"
            item["location"] = "returned"
            self.results["receipts"].append({"id": item_id, "status": "Returned"})
            self.results["returned"].append(item_id)
            self.loan = None
            if len(self.results["returned"]) == len(self.stock):
                self.finish(world, "STOCK_RETURNED", "All three cases returned. Trial inventory reconciled.")
            else:
                self.advance(world, f"{item_id} returned. Review the remaining cases.", to=1)


def migrate_variant(record):
    """Resolve a family-only label without changing the saved record identity."""
    family_key = record.get("family")
    variant_key = record.get("variant") or family_key
    entry = CATALOG.get(variant_key)
    family = CATALOG.get(family_key)
    valid = entry and family and entry.family == family.family
    if not valid:
        return {**record, "status": "Unavailable · retain for review"}
    return {**record, "variant": variant_key, "label": entry.label,
            "licence": entry.licence, "effect": entry.effect, "status": "Recognised"}


class VariantTrials(Operation):
    steps = 4

    def __init__(self, world):
        super().__init__(world)
        self.approval = None
        self.results = {"comparison": None, "delegation": None, "migration": None}
        self.note(world, "Factory acceptance opened. A badge carries a separate permission record.")

    def describe(self, world, ship):
        if self.index == 1:
            return Card("Compare the Rocket records", "The Unguided case is on a standard loan. The Guided case needs approval.",
                        "The family stays Rocket in either case. Identify the standard offer.",
                        (("read_unguided", "Unguided · standard loan"), ("read_guided", "Guided · licensed review")))
        if self.index == 2:
            return Card("Approve factory review", "Assign one inspector to a Smart documentation review.",
                        "The review permission belongs to the watch granting it. It ends on transfer.",
                        (("delegate_review", "Delegate the Smart review"), ("review_specialist", "Check specialist licence")),
                        "command")
        if self.index == 3:
            if self.approval:
                return Card("End the review grant", "Release or transfer the granting watch, or close its delegation.",
                            "The Smart approval does not give the inspector a seat.",
                            (("close_review", "Close delegation"),), "command")
            return Card("Review ended", "Compare the final review record with the original approval.",
                        "The receipt preserves the original owner and the reason the grant ended.",
                        (("verify_review", "Acknowledge ended delegation"),))
        return Card("Migrate a family-only record", "The old Torpedo record has no variant badge.",
                    "The documented Standard default keeps the original item ID.",
                    (("migrate_record", "Load legacy item FV-14"),), "engineering")

    def metrics(self, world, ship):
        delegation = self.results["delegation"]
        family, variant = {1: ("Rocket", "Unguided / Guided"), 2: ("Torpedo", "Smart"),
                           3: ("Torpedo", "Smart"), 4: ("Torpedo", "Standard")}[self.index]
        return [("Family", family), ("Variant", variant),
                ("Review", delegation["status"] if delegation else "No delegation"),
                ("Approval owner", delegation["seat"] if delegation else "—"),
                ("Saved record", "FV-14")]

    def _end_review(self, world, reason):
        self.approval = None
        self.results["delegation"]["status"] = reason
        self.note(world, f"Delegation ended · {reason}.")

    def choose(self, world, ship, action, events):
        if action == "read_guided":
            return "licence_required"
        if action == "read_unguided":
            self.results["comparison"] = "Unguided · standard loan"
            self.advance(world, "Factory badge and loan permission confirmed.")
        elif action == "review_specialist":
            return "specialist_preview_only"
        elif action == "delegate_review":
            seat = self.duty(ship, "command")
            grant = ship.pilot.grants[seat]
            self.approval = {"seat": seat, "grant": grant}
            self.results["delegation"] = {"seat": seat, "grant": grant, "status": "Active"}
            self.advance(world, "Smart documentation review approved for this watch grant.")
        elif action == "close_review":
            self._end_review(world, "Closed by owner")
        elif action == "verify_review":
            self.advance(world, "Ended review acknowledged. Open the older item record.")
        else:
            record = {"id": "FV-14", "family": "torpedo"}
            self.results["migration"] = migrate_variant(record)
            self.finish(world, "RECORD_VERIFIED", "FV-14 retained its identity · Torpedo · Standard.")

    def update(self, world, ship, events):
        if self.approval:
            seat = self.approval["seat"]
            if ship.pilot.seats[seat] is None or ship.pilot.grants[seat] != self.approval["grant"]:
                self._end_review(world, "Watch transferred")
                self.serial += 1

    def restore(self, state, tick):
        super().restore(state, tick)
        if self.approval:
            self.approval = None
            self.results["delegation"]["status"] = "Session restored"
            self.serial += 1
            self.log = [*self.log[-31:], [tick, "Review grant closed on restore."]]


@lru_cache(maxsize=4)
def mounted_trial_badge(hull_id, key):
    return CATALOG[key].variant if hull_eligible(load_hull(hull_id), key) else "Absent"


class MountTrials(Operation):
    steps = 3
    records = {
        "canopy": ("kestrel_recon", "rail_fixed", "FL-K-01"),
        "deck": ("corvette_escort", "rail_fixed", "FL-C-01"),
        "cic": ("bastion_gunship", "rail_gimbal", "FL-B-02"),
        "tug": ("heavy_tug", "rail_fixed", "—"),
    }

    def __init__(self, world):
        super().__init__(world)
        self.selected = None
        self.results = {"survey": {}, "summary": ""}
        self.note(world, "Inspection stands report installation records independently of imagery.")

    def _selected_record(self):
        hull, key, item_id = self.records[self.selected]
        return {"hull": hull, "id": item_id, "bridge": bridge_class_for_hull(hull),
                "mount": mounted_trial_badge(hull, key)}

    def describe(self, world, ship):
        if self.index == 1 and not self.selected:
            choices = tuple((f"inspect_{key}", f"Inspect {hull.replace('_', ' ').title()}")
                            for key, (hull, _, _) in self.records.items() if key not in self.results["survey"])
            return Card("Survey the stands", "Read the bridge card from four yard stands.",
                        "The installation ID is independent of the bridge class.", choices)
        if self.index == 1:
            return Card("Read the installation", "Record the mount class shown for this trial hull.",
                        "An absent mount keeps a named ship and an empty installation ID.",
                        (("fixed", "Fixed"), ("gimbal", "Tracking-gimbal"), ("absent", "Absent"), ("back", "Back")))
        if self.index == 2:
            return Card("Windowless CIC review", "The trial camera image is unavailable. Confirm the duplicate text manifest.",
                        "The report uses the same installation record when the camera view changes.",
                        (("manifest", "Read text manifest"), ("camera", "Use camera image")), "ops")
        return Card("Drydock receipt", "Check the text installation record against the signed survey.",
                    "Close the yard visit once the mounting class and installation identity agree.",
                    (("verify", "Sign inspection receipt"),), "engineering")

    def metrics(self, world, ship):
        record = self._selected_record() if self.selected else self.results["survey"].get("cic")
        metrics = [("Survey", f"{len(self.results['survey'])} / {len(self.records)}")]
        if record:
            metrics += [("Ship", record["hull"]), ("Bridge", record["bridge"]),
                        ("Installation", record["id"]), ("Mount", record["mount"])]
        return metrics

    def choose(self, world, ship, action, events):
        if action.startswith("inspect_"):
            self.selected = action.removeprefix("inspect_")
        elif action == "back":
            self.selected = None
        elif action in ("fixed", "gimbal", "absent"):
            record = self._selected_record()
            if record["mount"] != {"fixed": "Fixed", "gimbal": "Tracking-gimbal", "absent": "Absent"}[action]:
                return "mount_record_mismatch"
            self.results["survey"][self.selected] = record
            self.selected = None
            if len(self.results["survey"]) == len(self.records):
                self.advance(world, "All four bridge records confirmed.")
            else:
                self.note(world, f"Recorded {record['hull']} · {record['mount']}.")
        elif action == "camera":
            return "trial_camera_unavailable"
        elif action == "manifest":
            self.results["summary"] = self.results["survey"]["cic"]["id"]
            self.advance(world, f"Text manifest displays {self.results['summary']}.")
        else:
            self.finish(world, "SURVEY_SIGNED", "Four installations reconciled. Yard survey signed.")


OFFER_TERMS = {
    "standard": ("Conventional", "ceres_combine", "", "Routine delivery", 0, "Pier cargo shift"),
    "em": ("EM case", "coalition_navy", "sealed_transit", "Service interruption review", 4, "Service restoration"),
    "nuclear": ("Nuclear case", "coalition_navy", "restricted_transit", "Public inquiry", 16, "Hearing attendance"),
    "special": ("Isolation case", "pallas_syndicate", "quarantine_transit", "Quarantine claim", 8, "Custody inventory"),
}
CONSENT_TERMS = {
    1: "Restricted cargo props appear. Normal civilian transfer rules apply.",
    2: "Restricted cargo props appear and a service outage is depicted.",
}


class RestrictedContract(Operation):
    steps = 3

    def __init__(self, world):
        super().__init__(world)
        self.offer = None
        self.account = {"credits": 24, "sponsor": "coalition_navy", "licences": ["sealed_transit"]}
        self.rule_version = 0
        self.consents = {}
        self.results = {"contract": None, "custom_admission": None}
        self.note(world, "Standard cargo is available. The named restricted offers are optional.")

    @staticmethod
    def _participants(ship):
        # Use each currently held grant, so reconnect and handoff require a
        # fresh decision. Unseated viewers haven't joined the exercise queue.
        return {seat: ship.pilot.grants[seat] for seat, holder in ship.pilot.seats.items()
                if holder is not None}

    def _vote(self, seat, grant):
        vote = self.consents.get(seat)
        if vote and vote["grant"] == grant and vote["version"] == self.rule_version:
            return vote["accept"]
        return None

    def _poll(self, ship):
        votes = {seat: self._vote(seat, grant) for seat, grant in self._participants(ship).items()}
        pending = next((seat for seat, accept in votes.items() if accept is None), None)
        return votes, pending

    def _eligibility(self, ship, key):
        _, sponsor, licence, _, liability, _ = OFFER_TERMS[key]
        if not licence:
            return None
        if ship.systems.hull_id not in ("corvette_escort", "bastion_gunship"):
            return "incompatible_hull"
        if sponsor == "coalition_navy" and sponsor != self.account["sponsor"]:
            return "faction_exclusive"
        if licence not in self.account["licences"]:
            return "licence_required"
        if liability > self.account["credits"]:
            return "insufficient_credits"
        return None

    def describe(self, world, ship):
        if self.index == 1 and self.offer is None:
            return Card("Cargo offers", "The pier has an ordinary delivery and three optional sealed cases.",
                        "Review the publisher, permit, liability and follow-up before committing.",
                        tuple((f"read_{key}", values[0]) for key, values in OFFER_TERMS.items()), "command")
        if self.index == 1:
            _, _, _, consequence, _, _ = OFFER_TERMS[self.offer]
            error = self._eligibility(ship, self.offer)
            brief = REFUSALS[error] if error else f"Declared consequence · {consequence}."
            options = (("decline_offer", "Decline and keep ordinary delivery"),)
            if self.offer != "standard":
                options += (("route_custody", "Refer case to licensed custody"),)
            if not error:
                options += (("sign_offer", "Accept contract"),)
            return Card("Disclosed terms", brief, "The liability and follow-up are recorded on the contract receipt.",
                        options, "command")
        if self.index == 2:
            return Card("Review civilian report", "Open the settlement record to read the condition of the pier and the next job.",
                        "The training contract and its credits stay in this save.",
                        (("settle", "File contract receipt"),), "command")
        if not self.rule_version:
            return Card("Custom exercise lobby", "The standard rules exclude restricted props.",
                        "The host can propose optional rules. Each participating watch must accept them.",
                        (("continue_standard", "Continue under standard rules"), ("opt_in", "Disclose restricted rules")),
                        "command")
        votes, pending = self._poll(ship)
        if pending is not None:
            return Card(f"Review rules v{self.rule_version}", CONSENT_TERMS[self.rule_version],
                        "Respond for your own watch. A rule revision requires fresh approval.",
                        (("accept_rules", "Accept these rules"), ("decline_rules", "Decline these rules")), pending)
        choices = (("continue_standard", "Continue under standard rules"),)
        if self.rule_version < max(CONSENT_TERMS):
            choices += (("revise_rules", "Disclose revised rules"),)
        if votes and all(votes.values()):
            choices += (("join_custom", "Enter restricted exercise"),)
        all_accepted = votes and all(votes.values())
        return Card(f"Admission · rules v{self.rule_version}", "Every watch accepted." if all_accepted else
                    "At least one watch declined. Restricted entry is unavailable.",
                    "Review acceptance before entering the custom exercise.", choices, "command")

    def metrics(self, world, ship):
        if self.index == 3:
            votes, _ = self._poll(ship)
            return [("Rule version", self.rule_version), ("Review queue", len(votes)),
                    ("Accepted", sum(v is True for v in votes.values())),
                    ("Declined", sum(v is False for v in votes.values())), ("Balance", self.account["credits"])]
        if self.offer is None:
            return [("Balance", self.account["credits"]), ("Default terms", "Conventional")]
        item, source, licence, consequence, cost, follow_up = OFFER_TERMS[self.offer]
        return [("Offer", item), ("Publisher", SOURCE_NAMES[source]), ("Permit", licence or "Standard"),
                ("Liability", f"{cost} credits"), ("Consequence", consequence), ("Follow-up", follow_up)]

    def choose(self, world, ship, action, events):
        if action.startswith("read_"):
            self.offer = action.removeprefix("read_")
        elif action == "decline_offer":
            self.offer = "standard"
            self.note(world, "Offer declined. Ordinary work remains available at the pier.")
        elif action in ("sign_offer", "route_custody"):
            if action == "sign_offer":
                if error := self._eligibility(ship, self.offer):
                    return error
            disposition = "transfer" if action == "route_custody" else "accepted"
            self.results["contract"] = {"offer": self.offer, "disposition": disposition, "settled": False}
            self.advance(world, "Contract decision logged. Review the civilian report.")
        elif action == "settle":
            contract = self.results["contract"]
            _, source, _, consequence, cost, follow_up = OFFER_TERMS[contract["offer"]]
            if contract["disposition"] == "transfer":
                cost, consequence, follow_up = 0, "Referred to licensed custody", "Pier cargo shift"
            self.account["credits"] -= cost
            contract.update(settled=True, credits=self.account["credits"], liability=cost,
                            consequence=consequence, follow_up=follow_up, reputation={source: 1},
                            civilians="Pier crew accounted for")
            self.advance(world, f"Receipt filed · {consequence} · {cost} credits.")
        elif action in ("opt_in", "revise_rules"):
            self.rule_version += 1
            self.consents.clear()
            self.note(world, f"Host disclosed rules v{self.rule_version}. Consent is open.")
        elif action in ("accept_rules", "decline_rules"):
            _, seat = self._poll(ship)
            self.consents[seat] = {"grant": ship.pilot.grants[seat],
                                   "version": self.rule_version, "accept": action == "accept_rules"}
        elif action in ("join_custom", "continue_standard"):
            votes, _ = self._poll(ship)
            restricted = action == "join_custom"
            if restricted and (not self.rule_version or not votes or not all(votes.values())):
                return "fresh_consent_required"
            version = self.rule_version if restricted else 0
            self.results["custom_admission"] = {"version": version, "restricted": restricted,
                                                "seats": sorted(votes) if restricted else []}
            self.finish(world, "CONTRACT_REVIEWED", f"Receipt retained. Exercise entry under rules v{version}.")

    def restore(self, state, tick):
        super().restore(state, tick)
        if self.consents and not self.outcome:
            self.consents.clear()
            self.serial += 1
            self.log = [*self.log[-31:], [tick, "Restored lobby. Each watch must review the rules again."]]
