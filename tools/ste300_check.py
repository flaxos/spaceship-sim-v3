"""ShipOS STE-300 v1.0.0 Offline Vocabulary & Copy Contract Checker.

Validates the normative vocabulary bank (`data/copy/ste300_bank.json`),
excluded story proposals (`data/copy/ste300_story_proposals.json`),
Living Sol operational extensions (`data/copy/ste300_living_sol_additions.json`),
exceptions register (`data/copy/ste300_exceptions.json`), migration map
(`data/copy/ste300_migration_map.json`), and regression cases
(`data/copy/ste300_cases.json`), and provides reusable `lint_record()` checks
for A10 copy governance.

Usage:
    python3 -m tools.ste300_check
"""
from __future__ import annotations

import collections
import json
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
COPY_DIR = ROOT / "data" / "copy"

# Canonical editorial intent -> approved command label mapping (not wire commands).
CANONICAL_LABELS: dict[str, str] = {
    "approve_plan": "Approve flight plan",
    "replan": "Recalculate route",
    "calculate_route": "Calculate route",
    "cut": "Cut thrust",
    "pause_plan": "Pause flight plan",
    "abort_plan": "Abort flight plan",
    "settings": "Connection settings",
    "map": "Sol navigation",
    "deliver": "Deliver cargo",
    "load": "Load cargo",
    "disembark": "Disembark passengers",
    "board": "Board passengers",
    "refresh": "Refresh offers",
    "claim": "Claim Helm",
    "release": "Release Helm",
    "view": "View flight plan",
}

BLOCKED_LEGACY_RE = re.compile(
    r"\b(?:approve autonomous plan|recompute|hard cut|sol astrogation|sync token|"
    r"oops|game-changer|delve into|synergy|SYS NOMINAL|ATMO OK)\b",
    re.IGNORECASE,
)

RAW_TECH_RE = re.compile(
    r"(?:\bBCI:|\bSOL_ICRF\b|\b(?:TTI|VREL|CLS|INTRA_SOI|HARD_LATCH|BORE|JCE|GMB)\b|Δv|\b\w+_\w+\b)"
)

FRANCHISE_NAME_RE = re.compile(
    r"Epstein|Tycho Station|Tycho Union|\bJuice\b|\bRocinante\b|\bMCRN\b|\bUNN\b|\bBelter\b",
    re.IGNORECASE,
)

UNIT_SYMBOLS = r"(?:km/s|m/s²|m/s|km|kg|m|ms|s|min|h|K|kPa|Cr|kW|N)"
BAD_UNIT_RE = re.compile(r"\d" + UNIT_SYMBOLS + r"\b|\d\s+[°%]|\d\s+(?:kgs|secs|KM|kms|cr|M/S|KG|CR)\b")
OUTCOME_WORDS_RE = re.compile(r"\b(paid|delivered|docked|approved|settled|armed|loaded)\b", re.IGNORECASE)


def norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _require(ok: bool, message: Any) -> None:
    if not ok:
        raise ValueError(str(message))


def validate_term_file(
    records: dict[str, Any],
    expected_status: str,
    seen_terms: set[str],
    seen_ids: set[str],
) -> collections.Counter[str]:
    _require(
        records.get("status") == expected_status and records.get("version") == "1.0.0",
        f"Unexpected header status/version: {records.get('status')!r} / {records.get('version')!r}",
    )
    counts: collections.Counter[str] = collections.Counter()
    is_proposal = "proposal" in expected_status
    for r in records.get("terms", []):
        for k in ("id", "term", "category", "pos", "meaning", "scope", "example", "source"):
            _require(isinstance(r.get(k), str) and r[k].strip() == r[k] and bool(r[k]), (k, r))
        key = norm(r["term"])
        _require(key not in seen_terms, f"Duplicate normalized term: {r['term']!r}")
        _require(r["id"] not in seen_ids, f"Duplicate term ID: {r['id']!r}")
        _require(
            re.fullmatch(r"S3-" + r["category"].upper() + r"-\d{3}", r["id"]) is not None,
            f"Malformed term ID {r['id']!r} for category {r['category']!r}",
        )
        _require(
            r["source"] in records["sources"] and (r["source"] == "F") == is_proposal,
            f"Invalid source {r['source']!r} for {r['id']}",
        )
        for k in ("forms", "aliases", "deprecated"):
            arr = r.get(k)
            _require(
                isinstance(arr, list)
                and all(isinstance(x, str) and x.strip() for x in arr)
                and len(arr) == len(set(arr)),
                f"Invalid list field {k} on {r['id']}",
            )
        _require(
            r["forms"][0] == r["term"] and not (set(r["aliases"]) & set(r["deprecated"])),
            f"Forms/alias/deprecated clash on {r['id']}",
        )
        _require(
            any(
                re.search(r"(?<!\w)" + re.escape(norm(x)) + r"(?!\w)", norm(r["example"]))
                for x in r["forms"]
            ),
            f"Example does not contain any declared form on {r['id']}: {r['example']!r}",
        )
        seen_ids.add(r["id"])
        seen_terms.add(key)
        counts[r["category"]] += 1
    return counts


def lint_record(r: dict[str, Any]) -> list[str]:
    """Run STE-300 operational copy rules on a structured copy record."""
    errors: set[str] = set()
    s = r["text"]
    kind = r["kind"]
    tier = r.get("tier", "simple")
    source = r.get("source", "local")

    if tier not in ("simple", "advanced") or kind not in (
        "command", "status", "alert", "error", "label", "tutorial",
    ):
        errors.add("schema")
    if s != s.strip() or not s or re.search(r" {2}|[!\t\n]", s):
        errors.add("format")
    if BLOCKED_LEGACY_RE.search(s):
        errors.add("legacy")
    if tier == "simple" and RAW_TECH_RE.search(s):
        errors.add("raw")
    if FRANCHISE_NAME_RE.search(s):
        errors.add("name")
    if kind in ("command", "label"):
        if s.endswith(".") or len(s) > 32 or s[:1].islower() or (s.isupper() and len(s) > 4):
            errors.add("label")
        if r.get("intent") and CANONICAL_LABELS.get(r["intent"]) != s:
            errors.add("intent")
    if kind == "command":
        if r.get("intent") not in CANONICAL_LABELS:
            errors.add("intent")
        if r.get("allowed") is not True and not r.get("disabled_reason"):
            errors.add("permission")
    if BAD_UNIT_RE.search(s):
        errors.add("unit")
    if (
        sorted(re.findall(r"\{([a-z][a-z0-9_]*)\}", s)) != sorted(r.get("slots", []))
        or re.search(r"[{}]", re.sub(r"\{[a-z][a-z0-9_]*\}", "", s))
    ):
        errors.add("slots")
    if kind in ("alert", "error"):
        if r.get("severity") not in ("critical", "warning", "caution", "info") or not r.get("action") or r["action"] not in s:
            errors.add("response")
        if kind == "alert" and not s.startswith(str(r.get("severity")).capitalize() + " · "):
            errors.add("severity")
    if source not in ("server", "estimate", "demo", "local", "stale", "unknown"):
        errors.add("source")
    if source == "demo" and ("Simulated" not in s or "[ACTUAL]" in s):
        errors.add("demo")
    if source == "estimate" and (not re.search(r"\[EST\.\]|\bestimat(?:e|ed)\b", s, re.I) or "[ACTUAL]" in s):
        errors.add("estimate")
    if source == "stale" and ("Stale" not in s or "age" not in s.lower() or "[ACTUAL]" in s):
        errors.add("freshness")
    if "[ACTUAL]" in s and source != "server":
        errors.add("authority")
    if source == "unknown" and re.search(r"\b0(?:\.0+)?\s*" + UNIT_SYMBOLS + r"\b", s):
        errors.add("missing")
    if OUTCOME_WORDS_RE.search(s) and kind == "status" and (source != "server" or not r.get("confirmed")):
        errors.add("outcome")
    if (r.get("context") == "drive" and re.search("hard latch", s, re.I)) or (
        r.get("context") == "berth" and "Drive cut" in s
    ):
        errors.add("latch")
    return sorted(errors)


def validate_all(copy_dir: Path = COPY_DIR) -> dict[str, Any]:
    seen_terms: set[str] = set()
    seen_ids: set[str] = set()

    bank_data = json.loads((copy_dir / "ste300_bank.json").read_text(encoding="utf-8"))
    bank_counts = validate_term_file(bank_data, "approved-in-design", seen_terms, seen_ids)

    story_data = json.loads((copy_dir / "ste300_story_proposals.json").read_text(encoding="utf-8"))
    story_counts = validate_term_file(story_data, "proposal-only", seen_terms, seen_ids)

    additions_data = json.loads((copy_dir / "ste300_living_sol_additions.json").read_text(encoding="utf-8"))
    additions_counts = validate_term_file(additions_data, "living-sol-extension", seen_terms, seen_ids)

    # Validate exceptions register
    exc_data = json.loads((copy_dir / "ste300_exceptions.json").read_text(encoding="utf-8"))
    exc_ids: set[str] = set()
    for exc in exc_data.get("exceptions", []):
        for k in ("id", "token", "rationale", "owner", "review_date"):
            _require(isinstance(exc.get(k), str) and bool(exc[k].strip()), f"Invalid exception field {k}: {exc}")
        _require(isinstance(exc.get("surfaces"), list) and len(exc["surfaces"]) > 0, f"Empty surfaces on {exc['id']}")
        _require(exc["id"] not in exc_ids, f"Duplicate exception ID {exc['id']}")
        exc_ids.add(exc["id"])

    # Validate migration map and cross-check every cited term_id
    mig_data = json.loads((copy_dir / "ste300_migration_map.json").read_text(encoding="utf-8"))
    for key in ("approval_vs_execution", "unavailable_vs_disabled", "docked_vs_arriving_vs_drive_cut_lock", "estimate_vs_settled_pay"):
        _require(key in mig_data.get("semantic_contracts", {}), f"Missing semantic contract: {key}")

    for row in mig_data.get("franchise_display_migrations", []) + mig_data.get("ceres_pilot_migrations", []):
        _require(bool(row.get("term_ids")), f"Missing term_ids on migration row: {row}")
        for tid in row["term_ids"]:
            _require(tid in seen_ids, f"Unknown STE-300 term ID {tid!r} referenced in migration row {row}")

    # Validate all official regression cases
    cases = json.loads((copy_dir / "ste300_cases.json").read_text(encoding="utf-8"))
    for idx, case in enumerate(cases, 1):
        got = lint_record(case)
        expected = sorted(case["expect"])
        _require(got == expected, f"STE-300 case #{idx} mismatch: got={got}, expected={expected}, case={case}")

    return {
        "approved_total": sum(bank_counts.values()),
        "approved_categories": dict(sorted(bank_counts.items())),
        "story_proposals_total": sum(story_counts.values()),
        "living_sol_additions_total": sum(additions_counts.values()),
        "exceptions_total": len(exc_ids),
        "franchise_migrations_total": len(mig_data.get("franchise_display_migrations", [])),
        "ceres_pilot_migrations_total": len(mig_data.get("ceres_pilot_migrations", [])),
        "cases_total": len(cases),
        "cases_positive": sum(1 for c in cases if not c["expect"]),
    }


def main() -> int:
    stats = validate_all(COPY_DIR)
    print(
        f"STE300_CHECK_OK: approved={stats['approved_total']}, "
        f"living_sol_additions={stats['living_sol_additions_total']}, "
        f"story_proposals={stats['story_proposals_total']} (excluded), "
        f"exceptions={stats['exceptions_total']}, "
        f"migrations={stats['ceres_pilot_migrations_total']}+{stats['franchise_migrations_total']}, "
        f"cases={stats['cases_total']} ({stats['cases_positive']} positive)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
