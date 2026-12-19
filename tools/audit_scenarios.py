#!/usr/bin/env python3
"""Automated 50-scenario manifest audit & invariant linter (PU-18 / ADR-092).

Checks every scenario manifest under flight_lab/scenarios/manifests/*.json for:
1. Schema validity and non-empty briefing / role_hint / win_conditions / loss_conditions.
2. Oriented 1:1 3D hull spawn clearance (abeam beam vs fore-aft length clearance).
3. Non-duplicate campaign victory rules (blocks silent empty-dock loopholes).
4. Readable interactive narrative hail timeouts (>= 1800 ticks / 30 s).
5. Deterministic 10-tick startup stability (outcome remains IN_PROGRESS, no crashes).
6. Wire snapshot budget (single-ship raw snapshot <= 15,000 B) and valid mission_brief/status.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.mission_brief import build_mission_brief  # noqa: E402
from flight_lab.scale_registry import hull_geometry  # noqa: E402
from flight_lab.scenarios.schema import MANIFEST_DIR, load_scenario  # noqa: E402
from flight_lab.simulation import Simulation  # noqa: E402

MAX_RAW_SINGLE_SHIP_BYTES = 15_000
MIN_INTERACTIVE_HAIL_TICKS = 1_800  # 30.0 s at 60 Hz


def _hull_half_extents(hull_id: str | None) -> tuple[float, float, float]:
    """Return (half_length_x, half_beam_y, half_height_z) in meters."""
    if not hull_id:
        return (12.0, 5.0, 4.0)
    try:
        geo = hull_geometry(hull_id)
        dims = geo.get("dimensions_m") or [32.0, 12.0, 8.0]
        return (float(dims[0]) * 0.5, float(dims[1]) * 0.5, float(dims[2]) * 0.5)
    except Exception:
        return (16.0, 6.0, 4.5)


def _oriented_box_overlap(pos_a: list[float], hull_a: str | None, pos_b: list[float], hull_b: str | None, margin_m: float = 2.0) -> bool:
    """Check whether two axis-aligned 1:1 ship hulls overlap at spawn (default facing +X)."""
    hx_a, hy_a, hz_a = _hull_half_extents(hull_a)
    hx_b, hy_b, hz_b = _hull_half_extents(hull_b)
    dx = abs(float(pos_a[0]) - float(pos_b[0]))
    dy = abs(float(pos_a[1]) - float(pos_b[1]))
    dz = abs(float(pos_a[2]) - float(pos_b[2]))
    return (
        dx < (hx_a + hx_b + margin_m)
        and dy < (hy_a + hy_b + margin_m)
        and dz < (hz_a + hz_b + margin_m)
    )


def audit_all(*, strict: bool = False, include_custom: bool = False, only_scenario: str | None = None) -> tuple[list[dict], list[str]]:
    reports: list[dict] = []
    errors: list[str] = []

    scenario_ids = [p.stem for p in sorted(MANIFEST_DIR.glob("*.json"))]
    if include_custom:
        from flight_lab.creation.registry import get_content_registry

        for csid in get_content_registry().list_custom_scenario_ids():
            if csid not in scenario_ids:
                scenario_ids.append(csid)
    if only_scenario:
        scenario_ids = [only_scenario]

    for sid in scenario_ids:
        sc_errs: list[str] = []
        try:
            data = load_scenario(sid)
        except Exception as exc:
            sc_errs.append(f"schema_invalid: {exc}")
            errors.append(f"{sid}: {sc_errs[-1]}")
            reports.append({"scenario_id": sid, "ok": False, "errors": sc_errs})
            continue

        # 1. Explicit player-facing briefing & win/loss metadata
        if not str(data.get("briefing") or "").strip():
            sc_errs.append("missing top-level briefing")
        if not str(data.get("role_hint") or "").strip():
            sc_errs.append("missing top-level role_hint")
        if not isinstance(data.get("win_conditions"), list) or not data["win_conditions"]:
            sc_errs.append("missing top-level win_conditions")
        if not isinstance(data.get("loss_conditions"), list) or not data["loss_conditions"]:
            sc_errs.append("missing top-level loss_conditions")

        brief = build_mission_brief(data)
        if "_" in brief["title"] or any("_" in w for w in brief["win_conditions"]) or any("_" in l for l in brief["loss_conditions"]):
            sc_errs.append("raw underscore token in mission_brief text")

        # 2. Ship-to-ship 1:1 hull spawn clearance
        ships = data.get("ships") or [data["ship"]]
        for i in range(len(ships)):
            for j in range(i + 1, len(ships)):
                sa, sb = ships[i], ships[j]
                if _oriented_box_overlap(sa["position_m"], sa.get("hull_id"), sb["position_m"], sb.get("hull_id")):
                    sc_errs.append(f"hull_spawn_overlap:{sa.get('id')}<->{sb.get('id')}")

        # 3. Campaign victory rule sanity (catch redundant/shadowing rules like duplicate dock_berth)
        obj = data.get("objective") or {}
        if obj.get("type") == "campaign_mission" and str(obj.get("victory_mode", "any")).lower() == "any":
            vcs = obj.get("victory_conditions") or ()
            dock_berths = [vc for vc in vcs if vc.get("kind") == "dock_berth"]
            seen_berth_ids: dict[str, list[dict]] = {}
            for vc in dock_berths:
                seen_berth_ids.setdefault(str(vc.get("berth_id") or ""), []).append(vc)
            for bid, rows in seen_berth_ids.items():
                if len(rows) > 1:
                    sc_errs.append(f"duplicate_dock_berth_rule:{bid}")

        # 4. Narrative interactive hail timeouts
        narr = data.get("narrative")
        if isinstance(narr, dict):
            for hail in narr.get("hails") or ():
                choices = hail.get("choices") or ()
                tmo = hail.get("timeout_ticks")
                if len(choices) >= 1 and tmo is not None and int(tmo) < MIN_INTERACTIVE_HAIL_TICKS:
                    sc_errs.append(f"hail_timeout_too_short:{hail.get('id')}={tmo}t<{MIN_INTERACTIVE_HAIL_TICKS}t")

        # 5. Deterministic 10-tick startup & wire byte budget check
        try:
            sim = Simulation(sid, seed=0)
            for _ in range(10):
                sim.step()
            if sim.finished:
                sc_errs.append(f"instant_finish_within_10_ticks:{sim.outcome}")
            sn = sim.snapshot_for(sim.primary_ship_id)
            raw_bytes = len(json.dumps(sn, separators=(",", ":")).encode("utf-8"))
            if raw_bytes > MAX_RAW_SINGLE_SHIP_BYTES:
                sc_errs.append(f"wire_budget_exceeded:{raw_bytes}B>{MAX_RAW_SINGLE_SHIP_BYTES}B")
            ms = sn.get("mission_status") or sim.mission_status_for(sim.primary_ship_id)
            if not isinstance(ms, dict) or not ms.get("step") or not ms.get("sit"):
                sc_errs.append("missing_live_mission_status")
        except Exception as exc:
            sc_errs.append(f"sim_startup_error:{exc}")
            raw_bytes = -1

        for e in sc_errs:
            errors.append(f"{sid}: {e}")
        reports.append({
            "scenario_id": sid,
            "ok": not sc_errs,
            "raw_bytes": raw_bytes,
            "errors": sc_errs,
        })

    return reports, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit all Spaceship Sim V3 scenario manifests.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on any finding.")
    parser.add_argument("--json", action="store_true", help="Print JSON summary.")
    parser.add_argument("--include-custom", action="store_true", help="Also audit Creation Suite user overlay scenarios.")
    parser.add_argument("--scenario", default=None, help="Audit a single scenario ID (stock or custom).")
    args = parser.parse_args(argv)

    reports, errors = audit_all(strict=args.strict, include_custom=args.include_custom, only_scenario=args.scenario)
    passed = sum(1 for r in reports if r["ok"])
    max_b = max((r.get("raw_bytes", 0) for r in reports), default=0)

    if args.json:
        print(json.dumps({"total": len(reports), "passed": passed, "max_raw_bytes": max_b, "errors": errors}, indent=2))
    else:
        print(f"Scenario audit: {passed}/{len(reports)} passed (max single-ship raw snapshot: {max_b} B <= {MAX_RAW_SINGLE_SHIP_BYTES} B)")
        for err in errors:
            print(f"  FAIL: {err}")

    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
