"""H-01 Verification: GitHub Actions CI workflow validity & required gates (ADR-152)."""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"


class TestH01CiWorkflow(unittest.TestCase):
    def test_ci_workflow_exists_with_required_gates(self) -> None:
        self.assertTrue(CI_PATH.is_file(), f"Missing CI workflow: {CI_PATH}")
        txt = CI_PATH.read_text(encoding="utf-8")
        self.assertIn("pull_request:", txt)
        self.assertIn("push:", txt)
        self.assertIn("branches: [main]", txt)
        self.assertIn("python3 -m tools.lint_lore_copy", txt)
        self.assertIn("python3 -m tools.audit_scenarios --strict", txt)
        self.assertIn("python3 -m unittest", txt)
        self.assertIn("SSV3_UAT_FEEDBACK_DIR", txt)
        # Ensure every referenced test module actually exists on disk
        mods = re.findall(r"\btests\.test_[a-z0-9_]+\b", txt)
        self.assertGreaterEqual(len(mods), 20, mods)
        for mod in mods:
            rel = mod.replace(".", "/") + ".py"
            self.assertTrue((ROOT / rel).is_file(), f"CI references missing module: {rel}")


if __name__ == "__main__":
    unittest.main()
