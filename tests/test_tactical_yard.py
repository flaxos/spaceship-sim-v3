"""Inventory identity, quote validation and crew consent through Tactical."""
from copy import deepcopy
import unittest

from flight_lab.hulls import VALID_HULLS, VALID_LOADOUTS, load_hull
from flight_lab.operations.yard import (CATALOG, fitting_refusal, hull_eligible,
                                       inventory_item, migrate_preset, migrate_variant)
from flight_lab.wire import (V3_STATIC_SCENARIO_KEYS, V3_STATIC_SHIP_KEYS, apply_v3_frame,
                             make_v3_keyframe, send_frame, strip_static_snapshot)
from test_tactical_watch import WatchCase


class YardDataTests(unittest.TestCase):
    def test_legacy_presets_keep_identity_on_every_hull(self):
        for hull_id in VALID_HULLS:
            hull = load_hull(hull_id)
            presets = [migrate_preset(hull, preset) for preset in VALID_LOADOUTS]
            self.assertEqual(len({item["id"] for item in presets}), len(VALID_LOADOUTS))
            for item in presets:
                self.assertEqual(item, migrate_preset(hull, item["preset"]))
            unknown = migrate_preset(hull, "legacy-yard-trial-X")
            self.assertEqual(unknown["id"], f"legacy/{hull_id}/legacy-yard-trial-X")
            self.assertIn("retain for review", unknown["status"])
            with self.subTest(hull=hull_id):
                self.assertEqual(hull_eligible(hull, "pdc"), hull_id != "heavy_tug")
                self.assertEqual(hull_eligible(hull, "winch"),
                                 hull_id in {"lab_courier", "heavy_tug", "bastion_gunship"})

    def test_first_blocking_reason_and_independent_permissions(self):
        hull = load_hull("corvette_escort")
        ledger = {"credits": 36, "space": 2, "reputation": {"ceres_combine": 5},
                  "sponsor": "tycho_union", "licences": [], "open": True}
        cases = [("winch", {}, {}, "incompatible_hull"),
                 ("certified", {"reputation": {}}, {}, "reputation_required"),
                 ("certified", {"space": 0}, {}, "insufficient_storage"),
                 ("certified", {"credits": 0}, {}, "insufficient_credits"),
                 ("certified", {}, {"expires": 10}, "offer_expired"),
                 ("certified", {}, {"location": "returned"}, "unavailable_stock"),
                 ("certified", {"open": False}, {}, "yard_closed"),
                 ("recovered", {}, {"location": "locker"}, "licence_required"),
                 ("exclusive", {"licences": ["coalition_certificate"]}, {}, "faction_exclusive"),
                 ("exclusive", {"sponsor": "coalition_navy"}, {}, "licence_required"),
                 ("exclusive", {"sponsor": "coalition_navy", "licences": ["coalition_certificate"]}, {}, None),
                 ("winch", {"credits": 0, "space": 0}, {"expires": 10}, "incompatible_hull")]
        for key, account, stock, expected in cases:
            with self.subTest(key=key, account=account, stock=stock):
                item = inventory_item("serial-005", key, **stock)
                self.assertEqual(fitting_refusal(hull, {**ledger, **account}, item, 10), expected)
                self.assertEqual(item["id"], "serial-005")
        for team in ("alpha", "bravo"):
            self.assertIsNone(fitting_refusal(hull, {**ledger, "team": team},
                                              inventory_item("serial-012", "certified"), 0))

    def test_variant_migration_is_deterministic_and_preserves_raw_unknown(self):
        record = {"id": "FV-41", "family": "torpedo"}
        migrated = migrate_variant(record)
        self.assertEqual(migrated["family"], "torpedo")
        self.assertEqual(migrated["variant"], "torpedo")
        self.assertEqual(migrated, migrate_variant(migrated))
        for variant in ("rocket_guided", "custom-000"):
            self.assertEqual(migrate_variant({**record, "variant": variant}), {
                **record, "variant": variant, "status": "Unavailable · retain for review",
            })
        self.assertEqual(CATALOG["torpedo_smart"].licence, "factory_delegation")
        self.assertEqual(migrate_variant({**record, "variant": "torpedo_guided"})["licence"], "guided_review")


class YardFixtureTests(WatchCase):
    def _options(self):
        return dict(self.view["options"])

    def test_cancel_and_loan_return_with_one_receipt_per_transaction(self):
        self.start("drydock_fit_01")
        self.do("import_preset", "quote_winch")
        self.assertIn("no matching mount", self.view["brief"])
        self.act("confirm_quote", denied="choice_unavailable")
        self.do("cancel_quote", "quote_recovered")
        self.assertIn("licence is missing", self.view["brief"])
        self.do("cancel_quote", "quote_loan")
        initial = deepcopy(self.sim.operation.ledger)
        self.act("cancel_quote")
        self.assertEqual(self.sim.operation.ledger, initial)
        self.act("quote_loan")
        serial = self.view["serial"]
        self.act("confirm_quote")
        self.send("tactical", action="confirm_quote", serial=serial, denied="stale_decision")
        self.assertEqual(self.sim.operation.ledger["credits"], 24)
        self.restore()
        self.send("claim", seat="tactical")
        self.do("inspect_fit", "return_loan")
        self.assertEqual(self.sim.outcome, "ORDER_SETTLED")
        receipt = deepcopy(self.sim.debrief["tactical"])
        self.assertEqual(receipt["credits"], 36)
        debit, credit = receipt["receipts"]
        self.assertEqual((credit["id"], credit["credit"], credit["location"]), (debit["id"], debit["debit"], "returned"))
        self.restore()
        self.assertEqual(self.sim.debrief["tactical"], receipt)

    def test_stale_quote_when_stock_changes_and_purchase_stays_registered(self):
        self.start("drydock_fit_01")
        self.do("import_preset", "quote_certified")
        self.sim.operation.ledger["revision"] += 1
        pre = deepcopy(self.sim.operation.ledger)
        self.act("confirm_quote", denied="choice_unavailable")
        self.assertEqual(pre, self.sim.operation.ledger)
        self.do("cancel_quote", "quote_certified", "confirm_quote", "inspect_fit", "register_fit")
        self.assertEqual(self.sim.debrief["tactical"]["credits"], 12)
        self.assertEqual(self.sim.operation.fit["location"], "registered")
        self.assertEqual(self.sim.operation.fit["source"], "ceres_combine")

    def test_inventory_round_trips_three_cases_and_refuses_wrong_badge(self):
        self.start("family_trials_01")
        for key in ("rocket", "missile", "torpedo"):
            self.act(f"inspect_{key}")
            if key == "missile":
                self.assertIn("lacks a matching", self.view["brief"])
            self.act("issue_loan")
            wrong = "rocket" if key != "rocket" else "missile"
            self.act(f"match_{wrong}", denied="family_mismatch")
            self.restore()
            self.send("claim", seat="tactical")
            self.do(f"match_{key}", "return_loan")
        records = self.sim.debrief["tactical"]["receipts"]
        self.assertEqual(self.sim.outcome, "STOCK_RETURNED")
        for first in range(0, 9, 3):
            seq = records[first:first + 3]
            self.assertEqual(len({record["id"] for record in seq}), 1)
            self.assertEqual([item["status"] for item in seq], ["Issued", "Inspected", "Returned"])

    def test_delegation_ends_on_handoff_and_restore(self):
        for reason in ("Session restored", "Watch transferred"):
            self.start("variant_trials_01")
            self.act("read_guided", denied="licence_required")
            self.act("read_unguided")
            self.send("claim", "captain", seat="command")
            self.act("review_specialist", "captain", denied="specialist_preview_only")
            self.act("delegate_review", "captain")
            self.assertEqual(self.sim.pilot.held_seats("t"), ["tactical"])
            if reason == "Session restored":
                self.restore()
                self.send("claim", seat="tactical")
            else:
                self.send("handoff_offer", "captain", seat="command", to_session="relief")
                self.send("handoff_accept", "relief", seat="command")
            self.do("verify_review", "migrate_record")
            self.assertEqual(self.sim.outcome, "RECORD_VERIFIED")
            results = self.sim.debrief["tactical"]
            self.assertEqual(results["delegation"]["status"], reason)
            self.assertEqual(results["migration"]["id"], "FV-14")
            self.assertEqual(results["migration"]["label"], "Torpedo · Standard")

    def test_mount_record_survives_camera_unavailability(self):
        self.start("mount_trials_01")
        self.do("inspect_canopy", "fixed", "inspect_deck", "fixed", "inspect_cic")
        self.act("fixed", denied="mount_record_mismatch")
        self.do("gimbal", "inspect_tug", "absent")
        self.act("camera", denied="trial_camera_unavailable")
        self.act("manifest")
        self.restore()
        self.send("claim", seat="tactical")
        self.act("verify")
        receipt = self.sim.debrief["tactical"]
        self.assertEqual(receipt["survey"]["tug"]["mount"], "Absent")
        self.assertEqual({item["bridge"] for item in receipt["survey"].values()},
                         {"SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"})
        self.assertEqual(receipt["summary"], receipt["survey"]["cic"]["id"])


class ConsentTests(WatchCase):
    def _options(self):
        return dict(self.view["options"])

    def test_default_and_decline_have_no_cost_or_reputation_change(self):
        self.start("unmarked_cargo_01")
        before = deepcopy(self.sim.narrative.reputation)
        self.act("read_nuclear")
        self.assertNotIn("sign_offer", self._options())
        self.do("decline_offer", "sign_offer", "settle", "continue_standard")
        receipt = self.sim.debrief["tactical"]
        self.assertEqual(receipt["contract"]["offer"], "standard")
        self.assertEqual(receipt["contract"]["credits"], 24)
        self.assertEqual(receipt["custom_admission"]["version"], 0)
        self.assertEqual(self.sim.narrative.reputation, before)

    def test_restricted_review_is_versioned_and_late_join_requires_own_vote(self):
        self.start("unmarked_cargo_01")
        self.do("read_em", "sign_offer", "settle")
        self.send("claim", "guest", seat="engineering")
        self.do("opt_in")
        self.act("accept_rules", denied="wrong_seat")
        self.act("decline_rules", "guest")
        self.act("accept_rules")
        self.assertNotIn("join_custom", self._options())
        self.act("revise_rules")
        self.assertEqual(self.sim.operation.rule_version, 2)
        self.act("accept_rules", "guest")
        self.act("accept_rules")
        self.assertIn("join_custom", self._options())
        self.send("claim", "late", seat="ops")
        self.assertNotIn("join_custom", self._options())
        self.act("accept_rules", "late")
        self.act("join_custom")
        result = deepcopy(self.sim.debrief["tactical"])
        self.assertEqual(result["custom_admission"], {
            "version": 2, "restricted": True, "seats": ["engineering", "ops", "tactical"],
        })
        self.assertEqual(result["contract"]["liability"], 4)
        self.assertEqual(result["contract"]["follow_up"], "Service restoration")
        self.restore()
        self.assertEqual(self.sim.debrief["tactical"], result)

    def test_receipt_once_and_old_acceptances_expire_on_restore(self):
        self.start("unmarked_cargo_01")
        self.do("read_em", "sign_offer", "settle", "opt_in", "accept_rules")
        self.assertIn("join_custom", self._options())
        self.restore()
        self.send("claim", seat="tactical")
        self.assertNotIn("join_custom", self._options())
        self.act("settle", denied="choice_unavailable")
        self.assertEqual(self.sim.operation.account["credits"], 20)
        self.do("accept_rules", "join_custom")
        self.assertEqual(self.sim.debrief["tactical"]["contract"]["credits"], 20)


class YardWireTests(WatchCase):
    def test_complete_yard_receipts_with_six_pins_fit_both_wire_versions(self):
        families = tuple(action for family in ("rocket", "missile", "torpedo")
                         for action in (f"inspect_{family}", "issue_loan", f"match_{family}", "return_loan"))
        cases = [
            ("drydock_fit_01", ("import_preset", "quote_loan", "confirm_quote", "inspect_fit", "return_loan")),
            ("family_trials_01", families),
            ("variant_trials_01", ("read_unguided", "delegate_review", "close_review", "verify_review",
                                   "migrate_record")),
            ("mount_trials_01", ("inspect_canopy", "fixed", "inspect_deck", "fixed", "inspect_cic",
                                 "gimbal", "inspect_tug", "absent", "manifest", "verify")),
            ("unmarked_cargo_01", ("read_em", "sign_offer", "settle", "opt_in", "accept_rules", "join_custom")),
        ]
        for fixture, choices in cases:
            with self.subTest(fixture=fixture):
                self.start(fixture)
                for i in range(6):
                    self.send("cic_pin", action="add", kind="WAYPOINT", label="W" * 24,
                              position_m=[418.0345 + i, -4484.0746 + i, 428.7891])
                snap = self.sim.snapshot()
                sid = self.sim.primary_ship_id
                meta = {"scenario": {k: snap[k] for k in V3_STATIC_SCENARIO_KEYS if k in snap},
                        "ships": {sid: {k: snap[k] for k in V3_STATIC_SHIP_KEYS if k in snap}}}
                for choice in choices:
                    self.act(choice)
                    snap = dict(self.sim.snapshot(), v=2, session="s" * 32, role="tactical",
                                held_seats=["tactical"])
                    self.assertLessEqual(len(send_frame(snap)), 15000)
                    frame = make_v3_keyframe(strip_static_snapshot(snap, meta))
                    self.assertLessEqual(len(send_frame(frame)), 15000)
                    restored = apply_v3_frame(None, frame, meta)
                    for key in ("tactical", "cic_pins", "debrief"):
                        self.assertEqual(restored[key], snap[key])
                self.assertTrue(self.sim.finished)
