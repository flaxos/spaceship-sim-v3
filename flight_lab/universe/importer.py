"""Read-only legacy v1/v2 checkpoint importer for Persistent Universe (PU-03, A25)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..fleet import ShipActor
from .runtime import UniverseRuntime
from .storage import UniverseStore


def import_legacy_checkpoint(
    store: UniverseStore,
    runtime: UniverseRuntime,
    source_path: str | Path,
    *,
    owner_account_id: str,
    placement_frame_id: str = "BCI:ceres",
    placement_position_m: tuple[float, float, float] = (700_000.0, 0.0, 0.0),
    placement_velocity_mps: tuple[float, float, float] = (0.0, 299.11548, 0.0),
    ship_id_prefix: str = "imp",
    dry_run: bool = False,
    scheduler: Any | None = None,
) -> dict[str, Any]:
    """Read-only import of a legacy v1/v2 scenario checkpoint into an explicit persistent frame.

    Guarantees:
    - Never mutates `source_path`.
    - Enforces SHA-256 idempotence via the `imports` table (repeats return `already_imported`).
    - Rejects ambiguous active combat (live hostile salvos or unacknowledged incoming threats).
    - Discards old ephemeral session authority, forces `unlimited_rcs=False`, holds old assist modes.
    """
    src = Path(source_path)
    if not src.exists():
        return {"ok": False, "reason": "source_not_found", "path": str(src)}
    raw_bytes = src.read_bytes()
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    # Idempotence check
    existing = store.conn.execute(
        "SELECT imported_ns, report_json FROM imports WHERE universe_id=? AND source_sha256=?",
        (runtime.universe_id, source_sha256),
    ).fetchone()
    if existing is not None:
        prev = json.loads(str(existing["report_json"]))
        return {
            "ok": True,
            "already_imported": True,
            "dry_run": bool(dry_run),
            "source_sha256": source_sha256,
            "previous_report": prev,
        }

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "reason": f"invalid_json:{exc}", "source_sha256": source_sha256}

    if not isinstance(payload, dict):
        return {"ok": False, "reason": "unsupported_checkpoint_structure", "source_sha256": source_sha256}

    # Detect ambiguous active combat (live salvos or incoming hostiles) -> reject cleanly!
    ships_raw = payload.get("ships") if isinstance(payload.get("ships"), dict) else {}
    outbound = payload.get("outbound_salvos") or payload.get("projectiles") or []
    if outbound:
        return {
            "ok": False,
            "reason": "ambiguous_active_combat",
            "detail": f"checkpoint contains {len(outbound)} active projectiles/salvos",
            "source_sha256": source_sha256,
        }
    for sid, sdata in ships_raw.items():
        if isinstance(sdata, dict) and sdata.get("salvos"):
            return {
                "ok": False,
                "reason": "ambiguous_active_combat",
                "detail": f"ship {sid} has active incoming salvos",
                "source_sha256": source_sha256,
            }

    # Collect ships to import (supports multi-ship v2 dict or single-ship v1 legacy layout)
    candidates: list[tuple[str, dict[str, Any]]] = []
    if ships_raw:
        for sid in sorted(ships_raw.keys()):
            if isinstance(ships_raw[sid], dict):
                candidates.append((str(sid), ships_raw[sid]))
    elif "systems" in payload or "motion" in payload:
        candidates.append((str(payload.get("ship_id", "legacy_ship")), payload))
    else:
        return {"ok": False, "reason": "no_importable_ships", "source_sha256": source_sha256}

    planned: list[dict[str, Any]] = []
    for idx, (orig_id, sdata) in enumerate(candidates):
        sys_d = sdata.get("systems", {}) if isinstance(sdata.get("systems"), dict) else {}
        hull_id = str(sys_d.get("hull_id") or sdata.get("hull_id") or "lab_courier")
        loadout_id = str(sys_d.get("loadout_id") or sdata.get("loadout_id") or "standard")
        new_id = f"{ship_id_prefix}_{orig_id}_{source_sha256[:8]}"
        pos = (
            float(placement_position_m[0]) + idx * 250.0,
            float(placement_position_m[1]),
            float(placement_position_m[2]),
        )
        planned.append({
            "original_ship_id": orig_id,
            "imported_ship_id": new_id,
            "hull_id": hull_id,
            "loadout_id": loadout_id,
            "frame_id": placement_frame_id,
            "position_m": list(pos),
            "velocity_mps": [float(v) for v in placement_velocity_mps],
            "main_fuel_kg": sys_d.get("main_fuel_kg"),
            "rcs_fuel_kg": sys_d.get("rcs_fuel_kg"),
            "authority_discarded": True,
            "assist_held": True,
        })

    report = {
        "ok": True,
        "already_imported": False,
        "dry_run": bool(dry_run),
        "source_path": str(src),
        "source_sha256": source_sha256,
        "imported_ships": planned,
    }
    if dry_run:
        return report

    for item in planned:
        rec = runtime.spawn_ship(
            item["imported_ship_id"],
            item["hull_id"],
            owner_account_id=owner_account_id,
            loadout_id=item["loadout_id"],
            position_m=item["position_m"],
            velocity_mps=item["velocity_mps"],
            frame_id=placement_frame_id,
        )
        if isinstance(rec.actor, ShipActor):
            a = rec.actor
            if item["main_fuel_kg"] is not None:
                a.systems.main_fuel_kg = max(0.0, min(a.systems.main_fuel_cap_kg, float(item["main_fuel_kg"])))
            if item["rcs_fuel_kg"] is not None:
                a.systems.rcs_fuel_kg = max(0.0, min(a.systems.rcs_fuel_cap_kg, float(item["rcs_fuel_kg"])))
            a.systems.unlimited_rcs = False
            a.assist.abort("legacy_import_hold")
            a.pilot.latch(runtime.clock.tick_index, "imported")
        if scheduler is not None:
            from .engineering import ShipEngineeringState
            from .propulsion import get_propulsion_profile
            from .scheduler import HybridShipNode

            eng = ShipEngineeringState(
                dry_mass_kg=3_800.0,
                main_fuel_kg=float(item["main_fuel_kg"]) if item["main_fuel_kg"] is not None else 620.0,
                main_fuel_cap_kg=1_200.0,
                rcs_fuel_kg=float(item["rcs_fuel_kg"]) if item["rcs_fuel_kg"] is not None else 120.0,
                rcs_fuel_cap_kg=150.0,
                reactor_power_w=500_000.0,
                radiator_area_m2=40.0,
            )
            scheduler.add_node(HybridShipNode(
                ship_id=item["imported_ship_id"],
                primary_body_id="ceres",
                epoch_ns=int(runtime.clock.sim_time_ns),
                position_m=tuple(float(x) for x in item["position_m"]),
                velocity_mps=tuple(float(v) for v in item["velocity_mps"]),
                frame_id=placement_frame_id,
                fidelity="ACTIVE",
                profile=get_propulsion_profile("ceres_courier_ntr"),
                engineering=eng,
            ))

    runtime._record_event(
        kind="legacy_checkpoint_imported",
        priority=10,
        entity_id=None,
        principal_id=owner_account_id,
        payload={"source_sha256": source_sha256, "ship_ids": [p["imported_ship_id"] for p in planned]},
    )

    store.save_runtime(runtime, create_checkpoint=True)
    store.conn.execute("BEGIN IMMEDIATE")
    try:
        store.conn.execute(
            "INSERT INTO imports(universe_id, source_sha256, imported_ns, report_json) VALUES(?,?,?,?)",
            (runtime.universe_id, source_sha256, int(runtime.clock.sim_time_ns), json.dumps(report, sort_keys=True)),
        )
        store.conn.execute("COMMIT")
    except Exception:
        store.conn.execute("ROLLBACK")
        raise

    return report
