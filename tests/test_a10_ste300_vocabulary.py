"""A10.1 Canonical ShipOS STE-300 Vocabulary, Semantic Contracts & Excel Export Tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from tools.export_ste300_xlsx import export_workbook
from tools.ste300_check import COPY_DIR, lint_record, validate_all


class TestA10Ste300Vocabulary(unittest.TestCase):
    def test_01_normative_bank_additions_proposals_and_cases_valid(self) -> None:
        stats = validate_all(COPY_DIR)
        self.assertEqual(stats["approved_total"], 1680)
        self.assertEqual(len(stats["approved_categories"]), 16)
        self.assertEqual(stats["story_proposals_total"], 12)
        self.assertEqual(stats["living_sol_additions_total"], 16)
        self.assertGreaterEqual(stats["exceptions_total"], 7)
        self.assertGreaterEqual(stats["ceres_pilot_migrations_total"], 15)
        self.assertGreaterEqual(stats["franchise_migrations_total"], 7)
        self.assertEqual(stats["cases_total"], 44)
        self.assertEqual(stats["cases_positive"], 18)

    def test_02_upstream_ste300_bank_sha256_integrity(self) -> None:
        # Verifies data/copy/ste300_bank.json remains verbatim to ShipOS-STE-300-v1.zip
        bank_sha = hashlib.sha256((COPY_DIR / "ste300_bank.json").read_bytes()).hexdigest()
        story_sha = hashlib.sha256((COPY_DIR / "ste300_story_proposals.json").read_bytes()).hexdigest()
        self.assertEqual(bank_sha[:16], "9e6f7d2e64b078cd")
        self.assertEqual(story_sha[:16], "15526f95555a49dc")

    def test_03_living_sol_semantic_contracts_enforced_by_linter(self) -> None:
        # 1. Approval != Execution: unconfirmed 'approved' or premature 'departing' flagged
        self.assertIn(
            "outcome",
            lint_record({
                "kind": "status", "tier": "simple", "source": "local",
                "confirmed": False, "text": "Flight plan approved",
            }),
        )
        self.assertEqual(
            lint_record({
                "kind": "status", "tier": "simple", "source": "server",
                "confirmed": True, "text": "Flight plan approved",
            }),
            [],
        )

        # 2. Unavailable != Disabled: disallowed command without disabled_reason fails
        self.assertIn(
            "permission",
            lint_record({
                "kind": "command", "intent": "claim", "allowed": False,
                "text": "Claim Helm",
            }),
        )
        self.assertEqual(
            lint_record({
                "kind": "command", "intent": "claim", "allowed": False,
                "disabled_reason": "View only. Only authorized crew can claim Helm.",
                "text": "Claim Helm",
            }),
            [],
        )

        # 3. Drive cut lock vs berth hard latch disambiguation
        self.assertIn(
            "latch",
            lint_record({
                "kind": "status", "tier": "simple", "source": "server",
                "confirmed": True, "context": "drive", "text": "Hard latch engaged",
            }),
        )
        self.assertEqual(
            lint_record({
                "kind": "status", "tier": "simple", "source": "server",
                "confirmed": True, "context": "drive",
                "text": "Drive cut locked. Return controls to neutral. Re-arm Helm.",
            }),
            [],
        )

        # 4. Franchise display leaks caught; original Living Sol names pass
        for bad in ("Epstein Torch online", "Tycho Station dock", "Juice 3 doses", "MCRN patrol", "UNN frigate", "Belter crew"):
            self.assertIn(
                "name",
                lint_record({"kind": "status", "tier": "simple", "source": "server", "confirmed": True, "text": bad}),
                f"Expected franchise lint violation for {bad!r}",
            )
        for good in ("Longburn drive online", "Wick Yard dock", "Acceleration aid: 3 doses", "Coalition Navy patrol", "Belt veteran profile"):
            self.assertEqual(
                lint_record({"kind": "status", "tier": "simple", "source": "server", "confirmed": True, "text": good}),
                [],
                f"Expected clean pass for {good!r}",
            )

        # 5. SI unit casing rules
        self.assertIn("unit", lint_record({"kind": "status", "tier": "simple", "source": "server", "confirmed": True, "text": "450 KG water ice"}))
        self.assertIn("unit", lint_record({"kind": "status", "tier": "simple", "source": "server", "confirmed": True, "text": "2,200 CR received"}))
        self.assertEqual(
            lint_record({"kind": "status", "tier": "simple", "source": "server", "confirmed": True, "text": "Cargo delivered · 2,200 Cr received"}),
            [],
        )

    def test_04_stdlib_excel_review_workbook_export(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ste300-xlsx-") as td:
            out_xlsx = Path(td) / "ste300_review_workbook.xlsx"
            res = export_workbook(out_xlsx, COPY_DIR)
            self.assertTrue(out_xlsx.is_file())
            self.assertGreater(res["bytes"], 50_000)
            self.assertEqual(
                res["sheets"],
                [
                    "Summary",
                    "Approved_1680",
                    "LivingSol_Additions",
                    "Deprecated_24",
                    "Story_Proposals_12",
                    "Migration_and_Exceptions",
                ],
            )
            with zipfile.ZipFile(out_xlsx, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("[Content_Types].xml", names)
                self.assertIn("xl/workbook.xml", names)
                self.assertIn("xl/styles.xml", names)
                for i in range(1, 7):
                    sheet_path = f"xl/worksheets/sheet{i}.xml"
                    self.assertIn(sheet_path, names)
                    # Every worksheet XML must parse cleanly
                    root = ET.fromstring(zf.read(sheet_path))
                    rows = root.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row")
                    self.assertGreater(len(rows), 1, f"Sheet {i} unexpectedly empty")
                # Approved_1680 sheet must have header + 1680 rows = 1681
                s2 = ET.fromstring(zf.read("xl/worksheets/sheet2.xml"))
                s2_rows = s2.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row")
                self.assertEqual(len(s2_rows), 1681)


if __name__ == "__main__":
    unittest.main()
