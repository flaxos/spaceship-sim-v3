"""UAT-03 Automated Lore & Player Copy Linter (ADR-151).

Stdlib-only CLI checking docs/LORE_AND_COPY_GUIDE.md, static HTML frame pills,
primary-screen banned AI-slop/internal-spec phrases, Simple vs Advanced frame
label usage, and safe DOM API discipline in UAT JS modules.

Usage:
    python3 -m tools.lint_lore_copy
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]

GUIDE_REQUIRED_SECTIONS = (
    "Dual-Layer",
    "Canonical Replacement",
    "Banned",
)

BANNED_PHRASES = (
    "omniscient god-view",
    "overlay registry",
    "dag linter audit",
    "conservation laws satisfied",
    "proving telemetry",
    "stock-vs-modified diff",
    "delve into",
    "seamless experience",
    "cutting-edge",
    "game-changer",
    "unlock the power",
    "leverage the",
    "sys nominal · atmo ok",
    "pdc blind·roll",
    "moons: all (+prov)",
)

PRIMARY_COPY_FILES = (
    "web_cockpit/universe.html",
    "web_cockpit/creator.html",
    "web_cockpit/js/uat_feedback.js",
    "web_cockpit/js/uat_checklist.js",
    "cockpit/orbital_transfer_panel.gd",
    "cockpit/ops_panel.gd",
    "cockpit/instruments.gd",
)

STATIC_HTML_FILES = (
    "web_cockpit/universe.html",
    "web_cockpit/creator.html",
)

SAFE_DOM_JS_FILES = (
    "web_cockpit/js/uat_feedback.js",
    "web_cockpit/js/uat_checklist.js",
)

_UNSAFE_DOM_TOKEN = "inner" + "HTML"
_RAW_HTML_FRAME_RE = re.compile(r">\s*(?:BCI:[a-z0-9_]+|SOL_ICRF)\s*<", re.IGNORECASE)
_PILOT_RAW_FRAME_RE = re.compile(r'sit_txt\s*=.*_pretty_frame\(')


def lint_repo(root: Path = ROOT) -> list[str]:
    """Return a list of human-readable lint violation strings (empty means clean)."""
    errors: list[str] = []

    guide_path = root / "docs" / "LORE_AND_COPY_GUIDE.md"
    if not guide_path.is_file():
        errors.append("MISSING docs/LORE_AND_COPY_GUIDE.md")
    else:
        guide_txt = guide_path.read_text(encoding="utf-8")
        for sec in GUIDE_REQUIRED_SECTIONS:
            if sec.lower() not in guide_txt.lower():
                errors.append(f"docs/LORE_AND_COPY_GUIDE.md missing required section keyword: {sec!r}")

    for rel in PRIMARY_COPY_FILES:
        fp = root / rel
        if not fp.is_file():
            continue
        txt_lower = fp.read_text(encoding="utf-8").lower()
        for phrase in BANNED_PHRASES:
            if phrase in txt_lower:
                errors.append(f"{rel}: contains banned copy/jargon phrase {phrase!r}")

    for rel in STATIC_HTML_FILES:
        fp = root / rel
        if not fp.is_file():
            continue
        for lineno, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), start=1):
            if _RAW_HTML_FRAME_RE.search(line):
                errors.append(f"{rel}:{lineno}: static HTML exposes raw frame ID ({line.strip()})")

    for rel in SAFE_DOM_JS_FILES:
        fp = root / rel
        if not fp.is_file():
            continue
        if _UNSAFE_DOM_TOKEN in fp.read_text(encoding="utf-8"):
            errors.append(f"{rel}: contains disallowed unsafe DOM HTML sink token")

    orb_path = root / "cockpit" / "orbital_transfer_panel.gd"
    if orb_path.is_file():
        for lineno, line in enumerate(orb_path.read_text(encoding="utf-8").splitlines(), start=1):
            if _PILOT_RAW_FRAME_RE.search(line):
                errors.append(
                    f"cockpit/orbital_transfer_panel.gd:{lineno}: _pilot_sit_lbl must use _pretty_frame_plain()"
                )

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint player-facing lore and copy standards (UAT-03).")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root to inspect.")
    args = parser.parse_args(argv)

    errors = lint_repo(args.root)
    if errors:
        print(f"LORE COPY LINT FAILED ({len(errors)} issue(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"LORE COPY LINT OK ({len(PRIMARY_COPY_FILES)} primary UI files + guide verified)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
