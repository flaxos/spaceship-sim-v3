"""UAT-03 Automated Lore & Player Copy Linter (ADR-151).

Stdlib-only CLI checking docs/LORE_AND_COPY_GUIDE.md, static HTML frame pills,
primary-screen banned AI-slop/internal-spec phrases, Simple vs Advanced frame
label usage, and safe DOM API discipline in UAT JS modules.

Usage:
    python3 -m tools.lint_lore_copy
"""
from __future__ import annotations

import argparse
import hashlib
import json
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

DISPLAY_FRANCHISE_LEAKS = (
    ">Epstein Torch",
    ">Tycho Station<",
    ">Tycho Union<",
    "INJECT G-JUICE",
    "PRESET: MCRN AMBER",
    "PRESET: UNN COBALT",
    "the Tycho leg",
)

_UNSAFE_DOM_TOKEN = "inner" + "HTML"
_UNSAFE_OUTER_TOKEN = "outer" + "HTML"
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
        txt = fp.read_text(encoding="utf-8")
        txt_lower = txt.lower()
        for phrase in BANNED_PHRASES:
            if phrase in txt_lower:
                errors.append(f"{rel}: contains banned copy/jargon phrase {phrase!r}")
        for leak in DISPLAY_FRANCHISE_LEAKS:
            if leak in txt:
                errors.append(f"{rel}: contains disallowed franchise display string {leak!r}")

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

    # A10.6 context-aware governance: zero unsafe DOM sinks across all web_cockpit/js/*.js
    web_js_dir = root / "web_cockpit" / "js"
    if web_js_dir.is_dir():
        for jf in sorted(web_js_dir.rglob("*.js")):
            rel_js = jf.relative_to(root).as_posix()
            if rel_js in SAFE_DOM_JS_FILES:
                continue
            src = jf.read_text(encoding="utf-8")
            for tok in ("." + _UNSAFE_DOM_TOKEN, "." + _UNSAFE_OUTER_TOKEN, "document.write(", "eval("):
                if tok in src:
                    errors.append(f"{rel_js}: contains disallowed unsafe DOM/eval sink {tok!r}")

    orb_path = root / "cockpit" / "orbital_transfer_panel.gd"
    if orb_path.is_file():
        for lineno, line in enumerate(orb_path.read_text(encoding="utf-8").splitlines(), start=1):
            if _PILOT_RAW_FRAME_RE.search(line):
                errors.append(
                    f"cockpit/orbital_transfer_panel.gd:{lineno}: _pilot_sit_lbl must use _pretty_frame_plain()"
                )

    # A10.6 shared message registry sync & review queue integrity (validated when present)
    msg_src = root / "data" / "copy" / "shipos_messages_en.json"
    msg_gd = root / "cockpit" / "assets" / "copy" / "shipos_messages_en.json"
    if msg_src.is_file():
        try:
            doc = json.loads(msg_src.read_text(encoding="utf-8"))
            msgs = doc.get("messages")
            if not isinstance(msgs, dict) or len(msgs) < 40:
                errors.append("data/copy/shipos_messages_en.json must define >= 40 message keys")
            else:
                for k, entry in msgs.items():
                    if not isinstance(entry, dict) or not str(entry.get("text", "")).strip():
                        errors.append(f"data/copy/shipos_messages_en.json: key {k!r} missing non-empty text")
        except Exception as exc:
            errors.append(f"data/copy/shipos_messages_en.json invalid JSON: {exc}")
        if not msg_gd.is_file():
            errors.append("MISSING synced cockpit/assets/copy/shipos_messages_en.json")
        elif hashlib.sha256(msg_src.read_bytes()).hexdigest() != hashlib.sha256(msg_gd.read_bytes()).hexdigest():
            errors.append("cockpit/assets/copy/shipos_messages_en.json is out of sync with data/copy/shipos_messages_en.json")

    rq_path = root / "data" / "copy" / "lint_review_queue.json"
    if rq_path.is_file():
        try:
            rq = json.loads(rq_path.read_text(encoding="utf-8"))
            entries = rq.get("entries")
            if not isinstance(entries, list) or not entries:
                errors.append("data/copy/lint_review_queue.json must contain a non-empty entries list")
            else:
                for ent in entries:
                    for req_f in ("id", "file", "term", "disposition", "reason"):
                        if not str(ent.get(req_f, "")).strip():
                            errors.append(f"data/copy/lint_review_queue.json entry missing {req_f!r}")
        except Exception as exc:
            errors.append(f"data/copy/lint_review_queue.json invalid JSON: {exc}")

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
