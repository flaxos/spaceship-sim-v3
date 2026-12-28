"""CS-04 · Boss-Mode Live Director (Game Master / Live Ops Engine · ADR-099).

Strictly ADMIN-authenticated Game Master command processor for:
  1. Persistent Universe (`PersistentLiveDirector` wrapping `CeresPersistentWorld` on `gateway_v2.py`)
  2. Multi-Crew Standalone Sessions (`SimulationLiveDirector` wrapping `Simulation` on `FlightServer` + `api_gateway.py`)
  3. Standalone Creation Suite Rehearsal Sandbox (`SimulationLiveDirector` on `CreatorStudioServer` `:8780`)

Security & Simulation Invariants:
  - Every `/api/v2/admin/director/*` route rejects non-admin callers with HTTP 403 `{"ok": False, "error": "admin_required"}`.
  - Zero God-View fields are ever added to player `/api/v2/ships`, `/ws/v2/stream`, or Wire `v=3` snapshots (strict A21 FoW).
  - Pirate ambushes default to `broadcast_transponder=False` (owned by `npc_director` with zero player grants -> dark under A21 FoW).
  - Every station shortage/resupply, NPC freighter spawn, and dynamic contract preserves double-entry wallet & commodity conservation (`reconcile_ledger()["ok"] == True`, `phantom_replenishments == 0`).
  - Every mutating GM action emits a structured `director_action` audit event with `principal_id`, timestamp/tick, target, and summary.
"""
from __future__ import annotations

from collections import deque
import copy
import json
import math
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable
import uuid

from ..motion import add, norm, normalize, scale, sub
from ..scenarios import is_valid_scenario
from ..simulation import DT, Simulation
from ..subsystems import SubsystemSet
from .registry import get_content_registry
from .weapons_schema import validate_identifier


MAX_DIRECTOR_BOOKMARKS = 8
MAX_AUDIT_ENTRIES = 120

VALID_SPAWN_KINDS = frozenset({
    "pirate_ambush",
    "patrol_escort",
    "distress_vessel",
    "salvage_wreck",
    "npc_freighter",
    "player_ship",
    "canton_convoy",
})

VALID_SHIP_FAULTS = frozenset({
    "thermal_spike",
    "reactor_degrade",
    "hull_breach",
    "coolant_leak",
    "hud_emp_blackout",
    "fuel_leak",
    "radiation_storm",
    "he3_pellet_depletion",
    "clear_all_faults",
})

VALID_STATION_FAULTS = frozenset({
    "station_shortage",
    "station_resupply",
})


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_slug(raw: str, fallback: str = "gm_item") -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in str(raw or "").strip().lower())
    cleaned = cleaned.strip("_-")[:40]
    return cleaned or fallback


def _r3(vec: Any, digits: int = 2) -> list[float]:
    if isinstance(vec, (list, tuple)) and len(vec) >= 3:
        return [round(float(vec[0]), digits), round(float(vec[1]), digits), round(float(vec[2]), digits)]
    return [0.0, 0.0, 0.0]


class PersistentLiveDirector:
    """Authoritative Game Master controller for a live `CeresPersistentWorld` (PU)."""

    def __init__(
        self,
        world: Any,
        *,
        on_world_rebound: Callable[[], None] | None = None,
    ) -> None:
        self.world = world
        self.on_world_rebound = on_world_rebound
        self.spawned_entities: dict[str, dict[str, Any]] = {}
        self.audit_log: deque[dict[str, Any]] = deque(maxlen=MAX_AUDIT_ENTRIES)
        self._restore_persisted_director_meta()

    def bind_world(self, world: Any) -> None:
        self.world = world
        self._restore_persisted_director_meta()

    def _bookmark_dir(self) -> Path:
        db_p = Path(self.world.store.db_path)
        bdir = db_p.parent / "director_bookmarks"
        bdir.mkdir(parents=True, exist_ok=True)
        return bdir

    def _restore_persisted_director_meta(self) -> None:
        cfg = getattr(self.world.runtime, "config", {}) or {}
        meta = cfg.get("director_state_v1")
        if isinstance(meta, dict):
            raw_spawns = meta.get("spawned_entities")
            if isinstance(raw_spawns, dict):
                self.spawned_entities = {
                    str(k): dict(v)
                    for k, v in raw_spawns.items()
                    if isinstance(v, dict) and str(k) in self.world.scheduler.nodes
                }
            raw_audit = meta.get("audit_log")
            if isinstance(raw_audit, list):
                self.audit_log.clear()
                for item in raw_audit[-MAX_AUDIT_ENTRIES:]:
                    if isinstance(item, dict):
                        self.audit_log.append(dict(item))

    def _sync_director_meta_to_config(self) -> None:
        self.world.runtime.config["director_state_v1"] = {
            "spawned_entities": copy.deepcopy(self.spawned_entities),
            "audit_log": list(self.audit_log)[-60:],
        }

    def _record_audit(
        self,
        *,
        principal_id: str,
        action: str,
        target_id: str | None,
        summary: str,
        payload: dict[str, Any] | None = None,
        persist_now: bool = True,
    ) -> dict[str, Any]:
        clk = self.world.runtime.clock
        sim_s = round(int(clk.sim_time_ns) / 1_000_000_000.0, 2)
        ev = self.world.runtime._record_event(
            kind="director_action",
            priority=5,
            entity_id=target_id,
            principal_id=str(principal_id or "acc_admin"),
            payload={
                "action": str(action),
                "target_id": target_id,
                "summary": str(summary),
                "sim_time_s": sim_s,
                **(payload or {}),
            },
        )
        entry = {
            "event_seq": int(ev["event_seq"]),
            "utc": _utc_iso(),
            "sim_time_s": sim_s,
            "principal_id": str(principal_id or "acc_admin"),
            "action": str(action),
            "target_id": target_id or "--",
            "summary": str(summary),
        }
        self.audit_log.append(entry)
        self._sync_director_meta_to_config()
        if persist_now and not self.world.store.read_only:
            self.world.persist(clean_shutdown=False, create_checkpoint=False)
        return entry

    def _node_sol_pos(self, node: Any) -> list[float]:
        from ..universe.frames import SOL_ICRF, StateVector

        sv = StateVector(node.frame_id, int(node.epoch_ns), node.position_m, node.velocity_mps)
        sol_sv = self.world.catalogue.frames.transform(sv, SOL_ICRF)
        return _r3(sol_sv.position_m, 1)

    def _list_bookmarks(self) -> list[dict[str, Any]]:
        bdir = self._bookmark_dir()
        items: list[dict[str, Any]] = []
        for meta_p in sorted(bdir.glob("*.json")):
            try:
                doc = json.loads(meta_p.read_text(encoding="utf-8"))
                db_file = bdir / f"{doc['bookmark_id']}.db"
                if not db_file.is_file():
                    continue
                doc["size_bytes"] = int(db_file.stat().st_size)
                items.append(doc)
            except Exception:
                continue
        items.sort(key=lambda d: str(d.get("created_utc", "")), reverse=True)
        return items

    def _active_player_account_ids(self) -> list[str]:
        rows = self.world.store.conn.execute(
            "SELECT account_id, role FROM membership WHERE universe_id = ? AND revoked_utc IS NULL",
            (self.world.runtime.universe_id,),
        ).fetchall()
        out: list[str] = []
        for r in rows:
            aid = str(r["account_id"])
            if not aid.startswith("npc_"):
                out.append(aid)
        return sorted(set(out))

    def _set_transponder_visibility(self, ship_id: str, public_visible: bool) -> None:
        owner_aid = "npc_director"
        for aid in self._active_player_account_ids():
            if aid == owner_aid:
                continue
            if public_visible:
                try:
                    self.world.auth.grant_ship_role(owner_aid, ship_id, aid, "OBSERVER")
                except Exception:
                    pass
            else:
                try:
                    self.world.auth.revoke_ship_role(owner_aid, ship_id, aid, "OBSERVER")
                except Exception:
                    pass

    def get_state(self) -> dict[str, Any]:
        """Return FoW-unfiltered God-View snapshot of the entire Persistent Universe."""
        cat = self.world.catalogue
        rt = self.world.runtime
        clk = rt.clock
        now_ns = int(clk.sim_time_ns)

        bodies_out: list[dict[str, Any]] = []
        for bid in sorted(cat.bodies.keys()):
            b = cat.bodies[bid]
            bsv = cat.body_state_sol(bid, now_ns)
            bodies_out.append({
                "body_id": b.body_id,
                "name": b.name,
                "parent_id": b.parent_id,
                "radius_m": round(float(b.radius_m), 1),
                "gm_m3_s2": float(b.gm_m3_s2),
                "position_sol_m": _r3(bsv.position_m, 1),
            })

        occupied_berths: dict[str, list[str]] = {}
        for sid, n in self.world.scheduler.nodes.items():
            if n.fidelity == "DOCKED" and n.docked_station_id:
                occupied_berths.setdefault(n.docked_station_id, []).append(f"{n.docked_berth_id or 'berth'}:{sid}")

        from ..universe.frames import SOL_ICRF

        stations_out: list[dict[str, Any]] = []
        raw_stocks_attr = getattr(self.world.trade, "stocks", {})
        stocks_all = raw_stocks_attr() if callable(raw_stocks_attr) else raw_stocks_attr
        for st_id in sorted(cat.stations.keys()):
            st = cat.stations[st_id]
            sv_bci = cat.station_state_bci(st_id, now_ns)
            sv_sol = cat.frames.transform(sv_bci, SOL_ICRF)
            st_stocks = stocks_all.get(st_id, {})
            stations_out.append({
                "station_id": st.station_id,
                "name": st.name,
                "parent_body_id": st.parent_body_id,
                "public_visible": bool(st.public_visible),
                "position_bci_m": _r3(sv_bci.position_m, 1),
                "position_sol_m": _r3(sv_sol.position_m, 1),
                "port_count": len(st.ports),
                "occupied_berths": occupied_berths.get(st_id, []),
                "stocks": {
                    "main_fuel_kg": round(float(st_stocks.get("main_fuel_kg", 0.0)), 1),
                    "o2_kg": round(float(st_stocks.get("o2_kg", 0.0)), 1),
                    "rations_kg": round(float(st_stocks.get("rations_kg", 0.0)), 1),
                    "water_ice_kg": round(float(st_stocks.get("water_ice_kg", 0.0)), 1),
                    "repair_units": round(float(st_stocks.get("repair_units", 0.0)), 1),
                },
            })

        npc_ids = set(self.world.logistics.npc_ships.keys()) if self.world.logistics is not None else set()
        gm_ids = set(self.spawned_entities.keys())

        player_ships: list[dict[str, Any]] = []
        npc_ships: list[dict[str, Any]] = []
        spawned_list: list[dict[str, Any]] = []

        for sid in sorted(self.world.scheduler.nodes.keys()):
            node = self.world.scheduler.nodes[sid]
            rec = rt.registry.get(sid)
            eng = node.engineering
            sol_pos = self._node_sol_pos(node)
            ap = self.world.autonomy.active_plan_for_ship(sid) if hasattr(self.world.autonomy, "active_plan_for_ship") else None
            plan_summary = None
            if ap is not None:
                cand = getattr(ap, "candidate", None)
                plan_summary = {
                    "status": getattr(ap, "status", "ACTIVE"),
                    "stage": getattr(ap, "current_stage", ""),
                    "dest_station_id": getattr(cand, "dest_station_id", None),
                }

            if sid in gm_ids:
                meta = self.spawned_entities[sid]
                spawned_list.append({
                    "entity_id": sid,
                    "kind": meta.get("kind", "pirate_ambush"),
                    "label": meta.get("label", sid),
                    "hull_id": rec.actor.systems.hull_id if (rec and rec.actor) else meta.get("hull_id", "corvette_escort"),
                    "faction": meta.get("faction", "pirate"),
                    "hostile": bool(meta.get("hostile", False)),
                    "broadcast_transponder": bool(meta.get("broadcast_transponder", False)),
                    "primary_body_id": node.primary_body_id,
                    "fidelity": node.fidelity,
                    "position_m": _r3(node.position_m, 1),
                    "velocity_mps": _r3(node.velocity_mps, 2),
                    "position_sol_m": sol_pos,
                    "main_fuel_kg": round(float(eng.main_fuel_kg), 1),
                    "hull_integrity": round(float(eng.hull_integrity), 3),
                    "temp_k": round(float(eng.temp_k), 1),
                    "order": meta.get("order", "HOLD_ORBIT"),
                })
            elif sid in npc_ids:
                nrec = self.world.logistics.npc_ships[sid]
                npc_ships.append({
                    "ship_id": sid,
                    "ship_class": nrec.ship_class,
                    "role": nrec.role,
                    "faction": nrec.faction,
                    "region_id": nrec.region_id,
                    "status": nrec.status,
                    "current_station_id": nrec.current_station_id,
                    "dest_station_id": nrec.dest_station_id,
                    "cargo_commodity_id": nrec.cargo_commodity_id,
                    "fidelity": node.fidelity,
                    "primary_body_id": node.primary_body_id,
                    "docked_station_id": node.docked_station_id,
                    "position_m": _r3(node.position_m, 1),
                    "position_sol_m": sol_pos,
                    "main_fuel_kg": round(float(eng.main_fuel_kg), 1),
                    "hull_integrity": round(float(eng.hull_integrity), 3),
                    "temp_k": round(float(eng.temp_k), 1),
                })
            else:
                owner_id = rec.owner_account_id if rec is not None else "acc_captain"
                hull_id = rec.actor.systems.hull_id if (rec and rec.actor) else "lab_courier"
                player_ships.append({
                    "ship_id": sid,
                    "hull_id": hull_id,
                    "owner_account_id": owner_id,
                    "drive_profile": node.profile.profile_id,
                    "fidelity": node.fidelity,
                    "primary_body_id": node.primary_body_id,
                    "docked_station_id": node.docked_station_id,
                    "docked_berth_id": node.docked_berth_id,
                    "position_m": _r3(node.position_m, 1),
                    "velocity_mps": _r3(node.velocity_mps, 2),
                    "position_sol_m": sol_pos,
                    "main_fuel_kg": round(float(eng.main_fuel_kg), 1),
                    "main_fuel_cap_kg": round(float(eng.main_fuel_cap_kg), 1),
                    "rcs_fuel_kg": round(float(eng.rcs_fuel_kg), 1),
                    "o2_kg": round(float(eng.o2_kg), 1),
                    "o2_leak_kg_s": round(float(eng.o2_leak_kg_s), 5),
                    "temp_k": round(float(eng.temp_k), 1),
                    "t_trip_k": round(float(eng.t_trip_k), 1),
                    "thermal_tripped": bool(eng.thermal_tripped),
                    "radiator_deployed": bool(eng.radiator_deployed),
                    "battery_pct": round(100.0 * float(eng.battery_j) / max(1.0, float(eng.battery_cap_j)), 1),
                    "reactor_power_kw": round(float(eng.reactor_power_w) / 1000.0, 1),
                    "hull_integrity": round(float(eng.hull_integrity), 3),
                    "crew_stress": round(float(eng.crew_stress), 3),
                    "g_loc_active": bool(eng.g_loc_active),
                    "destroyed": bool(eng.destroyed),
                    "active_plan": plan_summary,
                })

        contracts_out: list[dict[str, Any]] = []
        for cid, ctr in sorted(self.world.trade.contracts.items()):
            if ctr.status in ("OPEN", "RESERVED", "ACCEPTED", "IN_PROGRESS"):
                contracts_out.append(ctr.to_dict())

        ledger_chk = self.world.trade.reconcile_ledger()
        return {
            "ok": True,
            "mode": "persistent_universe",
            "universe_id": rt.universe_id,
            "title": rt.name,
            "catalogue_version": cat.version,
            "lifecycle": rt.lifecycle,
            "clock": clk.snapshot_dict(),
            "allowed_rates": [0, 1, 4, 8, 16, 64, 256],
            "bodies": bodies_out,
            "stations": stations_out,
            "player_ships": player_ships,
            "npc_ships": npc_ships,
            "npc_total_count": len(npc_ships),
            "spawned_contacts": spawned_list,
            "active_contracts": contracts_out[:32],
            "commodities": sorted(list(stocks_all.get(stations_out[0]["station_id"], {}).keys())) if stations_out else [
                "main_fuel_kg", "water_ice_kg", "rations_kg", "o2_kg", "medical_kg", "repair_units"
            ],
            "ledger_ok": bool(ledger_chk.get("ok", True)),
            "bookmarks": self._list_bookmarks(),
            "audit_log": list(reversed(self.audit_log))[:50],
        }

    def spawn_entity(self, data: dict[str, Any], *, admin_principal_id: str = "acc_admin") -> tuple[int, dict[str, Any]]:
        from ..universe.propulsion import (
    get_propulsion_profile,
    is_valid_propulsion_profile,
    starter_engineering_specs_for_drive,
)
        from ..universe.engineering import ShipEngineeringState
        from ..universe.scheduler import HybridShipNode

        kind = str(data.get("entity_kind") or "pirate_ambush").strip().lower()
        if kind not in VALID_SPAWN_KINDS:
            return 400, {"ok": False, "error": f"invalid_entity_kind:{kind}"}

        reg = get_content_registry()
        default_hull = (
            "canton_ice_hauler" if kind == "canton_convoy"
            else ("heavy_tug" if kind == "salvage_wreck" else "corvette_escort")
        )
        hull_id = str(data.get("hull_id") or default_hull).strip().lower()
        if not reg.has_hull(hull_id):
            return 400, {"ok": False, "error": f"unknown_hull:{hull_id}"}

        drive_id = str(data.get("drive_profile") or "epstein_torch").strip().lower()
        if not is_valid_propulsion_profile(drive_id):
            drive_id = "ceres_courier_ntr"

        now_ns = int(self.world.runtime.clock.sim_time_ns)

        # 1. Docked controllable player ship
        if kind == "player_ship":
            st_id = str(data.get("station_id") or next(iter(sorted(self.world.catalogue.stations.keys())), "ceres_low_depot")).strip()
            res = self.world.spawn_player_ship(
                ship_id=data.get("entity_id") or data.get("ship_id"),
                hull_id=hull_id,
                station_id=st_id,
                berth_id=data.get("berth_id"),
                drive_profile=drive_id,
                owner_account_id=str(data.get("owner_account_id") or "acc_captain"),
                admin_principal_id=admin_principal_id,
            )
            if not res.get("ok"):
                return int(res.get("http_status", 400)), res
            self._record_audit(
                principal_id=admin_principal_id,
                action="spawn_player_ship",
                target_id=res["ship_id"],
                summary=f"Spawned controllable player ship '{res['ship_id']}' ({hull_id}) docked at {st_id}.",
                payload={"hull_id": hull_id, "station_id": st_id},
            )
            return 200, {"ok": True, "entity_kind": kind, **res}

        # 2. Conservation-safe NPC logistics freighter
        if kind == "npc_freighter":
            st_id = str(data.get("station_id") or next(iter(sorted(self.world.catalogue.stations.keys())), "ceres_low_depot")).strip()
            if st_id not in self.world.catalogue.stations:
                return 400, {"ok": False, "error": f"unknown_station:{st_id}"}
            raw_id = _safe_slug(str(data.get("entity_id") or f"npc_gm_{uuid.uuid4().hex[:6]}"), "npc_gm_hauler")
            if raw_id in self.world.scheduler.nodes:
                return 409, {"ok": False, "error": f"entity_id_exists:{raw_id}"}
            ship_cls = str(data.get("ship_class") or "REGIONAL_FREIGHTER").upper()
            nrec = self.world.logistics._spawn_npc_vessel(
                ship_id=raw_id,
                home_station_id=st_id,
                ship_class=ship_cls,
                faction=str(data.get("faction") or "ceres_combine"),
                epoch_ns=now_ns,
                from_treasury=True,
            )
            if nrec is None:
                return 400, {"ok": False, "error": "npc_freighter_spawn_failed"}
            self._record_audit(
                principal_id=admin_principal_id,
                action="spawn_npc_freighter",
                target_id=raw_id,
                summary=f"Spawned {ship_cls} NPC freighter '{raw_id}' at {st_id} (funded from Sol Treasury).",
                payload={"ship_class": ship_cls, "station_id": st_id},
            )
            return 200, {"ok": True, "entity_id": raw_id, "entity_kind": kind, "station_id": st_id, "ship_class": ship_cls}

        # 3. Tactical / Encounter / Distress / Salvage entity in BCI:<primary_body_id>
        raw_id = _safe_slug(str(data.get("entity_id") or f"gm_{kind[:6]}_{uuid.uuid4().hex[:5]}"), "gm_contact")
        if raw_id in self.world.scheduler.nodes:
            return 409, {"ok": False, "error": f"entity_id_exists:{raw_id}"}

        placement = str(data.get("placement_mode") or "relative_ship").strip().lower()
        bearing_rad = math.radians(float(data.get("bearing_deg", 0.0)))
        closing_mps = float(data.get("closing_mps", 0.0))

        if placement == "relative_ship":
            ref_sid = str(data.get("reference_ship_id") or "hesper_01").strip()
            ref_node = self.world.scheduler.nodes.get(ref_sid)
            if ref_node is None:
                return 404, {"ok": False, "error": f"unknown_reference_ship:{ref_sid}"}
            body_id = ref_node.primary_body_id
            dist_m = max(150.0, float(data.get("distance_km", 25.0)) * 1000.0)
            # Build local orbital tangent/radial basis in XY plane
            r_hat = normalize(ref_node.position_m, fallback=(1.0, 0.0, 0.0))
            v_hat = normalize(ref_node.velocity_mps, fallback=(-r_hat[1], r_hat[0], 0.0))
            perp_hat = normalize((-v_hat[1], v_hat[0], 0.0), fallback=(0.0, 1.0, 0.0))
            offset_dir = normalize(
                add(scale(v_hat, math.cos(bearing_rad)), scale(perp_hat, math.sin(bearing_rad))),
                fallback=(1.0, 0.0, 0.0),
            )
            pos_m = add(ref_node.position_m, scale(offset_dir, dist_m))
            vel_m = add(ref_node.velocity_mps, scale(offset_dir, -closing_mps))
        elif placement == "station":
            st_id = str(data.get("station_id") or next(iter(sorted(self.world.catalogue.stations.keys())), "ceres_low_depot")).strip()
            st = self.world.catalogue.stations.get(st_id)
            if st is None:
                return 404, {"ok": False, "error": f"unknown_station:{st_id}"}
            body_id = st.parent_body_id
            st_sv = self.world.catalogue.station_state_bci(st_id, now_ns)
            standoff_m = max(500.0, float(data.get("distance_km", 15.0)) * 1000.0)
            offset_dir = (math.cos(bearing_rad), math.sin(bearing_rad), 0.0)
            pos_m = add(st_sv.position_m, scale(offset_dir, standoff_m))
            vel_m = tuple(st_sv.velocity_mps)
        elif placement == "coordinates":
            body_id = str(data.get("body_id") or "ceres").strip().lower()
            if body_id not in self.world.catalogue.bodies:
                return 400, {"ok": False, "error": f"unknown_body:{body_id}"}
            raw_pos = data.get("position_m") or [750_000.0, 0.0, 0.0]
            pos_m = (float(raw_pos[0]), float(raw_pos[1]), float(raw_pos[2]))
            raw_vel = data.get("velocity_mps")
            if isinstance(raw_vel, list) and len(raw_vel) == 3:
                vel_m = (float(raw_vel[0]), float(raw_vel[1]), float(raw_vel[2]))
            else:
                body_obj = self.world.catalogue.bodies[body_id]
                r_mag = max(1.0, norm(pos_m))
                v_circ = math.sqrt(float(body_obj.gm_m3_s2) / r_mag) if float(body_obj.gm_m3_s2) > 0 else 0.0
                r_xy = max(1.0, math.hypot(pos_m[0], pos_m[1]))
                vel_m = (-v_circ * (pos_m[1] / r_xy), v_circ * (pos_m[0] / r_xy), 0.0)
        else:
            return 400, {"ok": False, "error": f"invalid_placement_mode:{placement}"}

        # Enforce 1:1 physical planetoid surface & ship collision clearance
        body_spec = self.world.catalogue.bodies.get(body_id)
        if body_spec is not None and float(body_spec.radius_m) > 0.0:
            min_r = float(body_spec.radius_m) * 1.03
            if norm(pos_m) < min_r:
                return 400, {"ok": False, "error": f"spawn_inside_body_hazard_shell:{body_id}"}
        for other_id, other_n in self.world.scheduler.nodes.items():
            if other_n.primary_body_id == body_id and norm(sub(pos_m, other_n.position_m)) < 60.0:
                return 400, {"ok": False, "error": f"spawn_clearance_violation_near:{other_id}"}

        # Ensure internal `npc_director` account exists without player visibility leaks
        if self.world.auth.get_account("npc_director") is None:
            self.world.auth.create_account("npc_director", "Live Director OPFOR/Contacts", role="MEMBER")

        hostile_default = (kind == "pirate_ambush")
        hostile = bool(data.get("hostile", hostile_default))
        # Strict A21 FoW: pirate ambushes spawn DARK by default (`broadcast_transponder=False`)!
        transponder_default = (kind in ("distress_vessel", "patrol_escort", "salvage_wreck", "canton_convoy"))
        broadcast_transponder = bool(data.get("broadcast_transponder", transponder_default))
        faction = str(data.get("faction") or ("pallas_syndicate" if hostile else ("ceres_combine" if kind == "canton_convoy" else "coalition_navy")))
        label = str(data.get("label") or f"{kind.replace('_', ' ').title()} ({raw_id})").strip()

        drive_specs = starter_engineering_specs_for_drive(drive_id)
        eng = ShipEngineeringState(**drive_specs)
        if kind == "salvage_wreck":
            eng.main_fuel_kg = 0.0
            eng.rcs_fuel_kg = 0.0
            eng.hull_integrity = 0.38
        elif kind == "distress_vessel":
            eng.main_fuel_kg = round(eng.main_fuel_cap_kg * 0.06, 2)
            eng.o2_leak_kg_s = 0.00025
            eng.hull_integrity = 0.62

        self.world.runtime.spawn_ship(
            raw_id,
            hull_id,
            owner_account_id="npc_director",
            position_m=list(pos_m),
            velocity_mps=list(vel_m),
            frame_id=f"BCI:{body_id}",
            drive_profile=drive_id,
            faction=faction,
        )
        rec_gm = self.world.runtime.registry.get(raw_id)
        if rec_gm is not None:
            rec_gm.is_npc = True
        node = HybridShipNode(
            ship_id=raw_id,
            primary_body_id=body_id,
            epoch_ns=now_ns,
            position_m=pos_m,
            velocity_mps=vel_m,
            fidelity="POWERED" if closing_mps != 0.0 else "COAST_ANALYTIC",
            profile=get_propulsion_profile(drive_id),
            engineering=eng,
            faction=faction,
        )
        self.world.scheduler.add_node(node)
        self.world.sync_ship_actors_from_nodes(ship_ids={raw_id})
        if broadcast_transponder:
            self._set_transponder_visibility(raw_id, True)

        meta = {
            "entity_id": raw_id,
            "kind": kind,
            "label": label,
            "hull_id": hull_id,
            "drive_profile": drive_id,
            "faction": faction,
            "hostile": hostile,
            "broadcast_transponder": broadcast_transponder,
            "order": "INTERCEPT" if closing_mps > 0 else "HOLD_ORBIT",
        }
        created_escort: dict[str, Any] | None = None
        if kind == "canton_convoy" and hasattr(self.world, "phase_b"):
            from ..universe.fleet_ops_phase_b import EscortContract
            from ..universe.trade import CURRENCY_MINOR_PER_CR

            pb = self.world.phase_b
            same_body_sts = [
                sid for sid, st in sorted(self.world.catalogue.stations.items())
                if st.public_visible and st.parent_body_id == body_id
            ]
            dest_st = str(data.get("dest_station_id") or (same_body_sts[-1] if same_body_sts else "ceres_high_depot")).strip()
            if dest_st not in self.world.catalogue.stations:
                dest_st = same_body_sts[-1] if same_body_sts else next(iter(sorted(self.world.catalogue.stations.keys())), "ceres_low_depot")
            orig_st = str(data.get("origin_station_id") or (same_body_sts[0] if same_body_sts else dest_st)).strip()
            rew_cr = max(100.0, min(5_000.0, float(data.get("reward_cr") or 420.0)))
            rew_minor = int(round(rew_cr * CURRENCY_MINOR_PER_CR))
            fund_wid = pb._funding_wallet_id(dest_st)
            esc_wid = pb._ensure_escrow_wallet()
            eid = f"esc_gm_{pb._next_seq()}"
            ok_e, _err_e = self.world.trade._transfer_money(
                debit_wallet_id=fund_wid,
                credit_wallet_id=esc_wid,
                amount_minor=rew_minor,
                settlement_ref=f"director_escort:{self.world.trade.universe_id}:{eid}",
                reason=f"director_canton_convoy_escrow:{raw_id}",
                epoch_ns=now_ns,
            )
            if ok_e:
                esc = EscortContract(
                    escort_id=eid,
                    code=f"ESC-GM-{pb._seq}",
                    title=str(data.get("escort_title") or f"Escort Ice Convoy {raw_id} -> {dest_st}").strip()[:80],
                    issuer_kind="DIRECTOR_CONVOY",
                    issuer_account_id=admin_principal_id,
                    issuer_wallet_id=fund_wid,
                    convoy_ship_id=raw_id,
                    origin_station_id=orig_st,
                    dest_station_id=dest_st,
                    reward_minor=rew_minor,
                    escrow_minor=rew_minor,
                    standing_faction=faction,
                    created_ns=now_ns,
                    updated_ns=now_ns,
                )
                pb.escorts[eid] = esc
                created_escort = esc.to_dict()
                meta["escort_id"] = eid

        self.spawned_entities[raw_id] = meta
        self._record_audit(
            principal_id=admin_principal_id,
            action="spawn_encounter",
            target_id=raw_id,
            summary=f"Spawned {kind} '{raw_id}' ({hull_id}, transponder={'PUBLIC' if broadcast_transponder else 'DARK_FOW'}) in BCI:{body_id}.",
            payload=meta,
        )
        out_sp: dict[str, Any] = {
            "ok": True,
            "entity_id": raw_id,
            "entity_kind": kind,
            "primary_body_id": body_id,
            "position_m": _r3(pos_m, 1),
            "velocity_mps": _r3(vel_m, 2),
            "broadcast_transponder": broadcast_transponder,
            "hostile": hostile,
        }
        if created_escort is not None:
            out_sp["escort"] = created_escort
        return 200, out_sp

    def inject_hail_or_contract(self, data: dict[str, Any], *, admin_principal_id: str = "acc_admin") -> tuple[int, dict[str, Any]]:
        from ..universe.astrodynamics import light_delay_ns
        from ..universe.clock import NS_PER_SECOND
        from ..universe.comms import CommsMessage
        from ..universe.npc_logistics import TREASURY_WALLET_ID
        from ..universe.trade import COMMODITY_SPECS, CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

        action_kind = str(data.get("action_kind") or "radio_hail").strip().lower()
        now_ns = int(self.world.runtime.clock.sim_time_ns)

        if action_kind == "science_anomaly":
            if not hasattr(self.world, "phase_b"):
                return 400, {"ok": False, "error": "phase_b_unavailable"}
            from ..universe.fleet_ops_phase_b import ScienceSurveyContract

            pb = self.world.phase_b
            body_id = str(data.get("target_body_id") or "ceres").strip().lower()
            if body_id not in self.world.catalogue.bodies:
                return 400, {"ok": False, "error": f"unknown_body:{body_id}"}
            same_sts = [
                sid for sid, st in sorted(self.world.catalogue.stations.items())
                if st.public_visible and st.parent_body_id == body_id
            ]
            sponsor_st = str(data.get("sponsor_station_id") or (same_sts[0] if same_sts else next(iter(sorted(self.world.catalogue.stations.keys())), "ceres_low_depot"))).strip()
            if sponsor_st not in self.world.catalogue.stations:
                return 400, {"ok": False, "error": f"unknown_sponsor_station:{sponsor_st}"}
            dep_id = str(data.get("target_deposit_id") or "").strip() or None
            if dep_id and dep_id not in getattr(self.world.mining, "deposits", {}):
                dep_id = None
            req_lab = max(0, min(3, int(data.get("required_lab_tier", 1))))
            bounty_cr = max(50.0, min(5_000.0, float(data.get("bounty_cr", 450.0))))
            bounty_minor = int(round(bounty_cr * CURRENCY_MINOR_PER_CR))
            sv_range_m = max(2_500.0, min(50_000.0, float(data.get("survey_range_m", 12_000.0))))
            title = str(data.get("title") or f"Deep-Sol Anomaly Spectroscopy ({body_id.title()})").strip()[:96]
            sv_id = f"sci_gm_{pb._next_seq()}"
            sv = ScienceSurveyContract(
                survey_id=sv_id,
                code=f"SCI-GM-{pb._seq}",
                title=title,
                target_body_id=body_id,
                target_deposit_id=dep_id,
                sponsor_station_id=sponsor_st,
                required_lab_tier=req_lab,
                survey_range_m=sv_range_m,
                sample_mass_kg=float(data.get("sample_mass_kg", 30.0)),
                bounty_minor=bounty_minor,
                escrow_minor=0,
                standing_faction=str(data.get("standing_faction") or "tycho_union").strip().lower(),
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            pb.surveys[sv_id] = sv
            self._record_audit(
                principal_id=admin_principal_id,
                action="inject_science_anomaly",
                target_id=sv_id,
                summary=f"Injected Science Anomaly '{sv.title}' at {body_id} (Lab T{req_lab}, {bounty_cr:.0f} Cr).",
                payload=sv.to_dict(),
            )
            return 200, {"ok": True, "action_kind": "science_anomaly", "survey": sv.to_dict()}

        if action_kind == "contract":
            src_st = str(data.get("source_station_id") or "").strip()
            dst_st = str(data.get("dest_station_id") or "").strip()
            comm_id = str(data.get("commodity_id") or "water_ice_kg").strip()
            qty_units = float(data.get("quantity_units", data.get("quantity_kg", 250.0)))
            reward_cr = float(data.get("reward_cr", 1500.0))
            deadline_h = max(0.5, float(data.get("deadline_hours", 48.0)))
            title = str(data.get("title") or f"DIRECTOR PRIORITY: {comm_id} -> {dst_st}").strip()

            if src_st not in self.world.catalogue.stations or dst_st not in self.world.catalogue.stations:
                return 400, {"ok": False, "error": "invalid_source_or_dest_station"}
            if src_st == dst_st:
                return 400, {"ok": False, "error": "source_and_dest_must_differ"}
            if comm_id not in COMMODITY_SPECS or qty_units <= 0 or reward_cr <= 0:
                return 400, {"ok": False, "error": "invalid_contract_commodity_or_amount"}

            qty_minor = max(1000, int(round(qty_units * MINOR_PER_UNIT)))
            reward_minor = max(100, int(round(reward_cr * CURRENCY_MINOR_PER_CR)))

            # Ensure source station physically holds enough unreserved stock (or top up baseline cleanly if requested)
            if bool(data.get("ensure_source_stock", True)):
                avail_m = self.world.trade.available_stock_minor(src_st, comm_id)
                if avail_m < qty_minor:
                    cur_slot = self.world.trade.inventory.get((src_st, comm_id))
                    cur_m = cur_slot.quantity_minor if cur_slot is not None else 0
                    self.world.trade.set_station_stock_minor(src_st, comm_id, cur_m + (qty_minor - avail_m))

            # Fund destination station issuer wallet from closed-system Sol Treasury if needed (zero phantom credits!)
            issuer_wid = f"wallet_station_{dst_st}"
            self.world.trade.ensure_wallet(issuer_wid)
            self.world.trade.ensure_wallet(TREASURY_WALLET_ID, owner_account_id="sol_treasury", initial_minor=200_000_000)
            cur_bal = int(self.world.trade.wallets[issuer_wid]["balance_minor"])
            if cur_bal < reward_minor:
                need_m = reward_minor - cur_bal
                if int(self.world.trade.wallets[TREASURY_WALLET_ID]["balance_minor"]) < need_m:
                    return 409, {"ok": False, "error": "sol_treasury_insufficient_for_contract_reward"}
                self.world.trade._transfer_money(
                    debit_wallet_id=TREASURY_WALLET_ID,
                    credit_wallet_id=issuer_wid,
                    amount_minor=need_m,
                    settlement_ref=f"director_ctr_fund:{uuid.uuid4().hex[:8]}",
                    reason=f"director_contract_grant:{dst_st}",
                    epoch_ns=now_ns,
                )

            ctr = self.world.trade.create_dynamic_contract(
                title=title,
                source_station_id=src_st,
                dest_station_id=dst_st,
                commodity_id=comm_id,
                quantity_minor=qty_minor,
                reward_minor=reward_minor,
                deadline_ns=now_ns + int(deadline_h * 3600.0 * NS_PER_SECOND),
                mission_kind=str(data.get("mission_kind") or "EMERGENCY"),
                source="DIRECTOR",
                epoch_ns=now_ns,
            )
            if ctr is None:
                return 400, {"ok": False, "error": "contract_creation_rejected"}
            self._record_audit(
                principal_id=admin_principal_id,
                action="inject_contract",
                target_id=ctr.contract_id,
                summary=f"Posted priority contract '{ctr.title}' ({qty_units:.0f} {comm_id}: {src_st} -> {dst_st}, {reward_cr:.0f} Cr).",
                payload=ctr.to_dict(),
            )
            return 200, {"ok": True, "action_kind": "contract", "contract": ctr.to_dict()}

        # Radio Hail injection
        speaker = str(data.get("speaker") or data.get("sender_id") or "SECTOR DIRECTOR").strip()
        text = str(data.get("text") or data.get("body") or "").strip()
        if not text or len(text) > 480:
            return 400, {"ok": False, "error": "hail_text_required_max_480_chars"}

        choices_raw = data.get("choices") if isinstance(data.get("choices"), list) else []
        choice_labels = [str(c.get("label") if isinstance(c, dict) else c).strip() for c in choices_raw if str(c).strip()]
        formatted_body = f"[{speaker}] {text}"
        if choice_labels:
            opts = " | ".join(f"[{idx + 1}] {lbl}" for idx, lbl in enumerate(choice_labels[:4]))
            formatted_body = f"{formatted_body} — OPTIONS: {opts}"
        formatted_body = formatted_body[:510]

        target_ship = str(data.get("target_ship_id") or "ALL_PLAYERS").strip()
        npc_ids = set(self.world.logistics.npc_ships.keys()) if self.world.logistics else set()
        gm_ids = set(self.spawned_entities.keys())
        if target_ship.upper() == "ALL_PLAYERS":
            recipients = [sid for sid in sorted(self.world.scheduler.nodes.keys()) if sid not in npc_ids and sid not in gm_ids]
        else:
            if target_ship not in self.world.scheduler.nodes:
                return 404, {"ok": False, "error": f"unknown_target_ship:{target_ship}"}
            recipients = [target_ship]

        respect_lt = bool(data.get("respect_light_delay", False))
        delivered_msgs: list[dict[str, Any]] = []
        created_hails: list[dict[str, Any]] = []
        structured_choices: list[dict[str, Any]] = []
        for idx, c in enumerate(choices_raw[:4]):
            if isinstance(c, dict):
                lbl = str(c.get("label") or "").strip()
                if not lbl:
                    continue
                structured_choices.append({
                    "id": _safe_slug(str(c.get("id") or f"choice_{idx + 1}"), f"choice_{idx + 1}"),
                    "label": lbl,
                    "require_iff": str(c.get("require_iff") or "").strip().upper() or None,
                    "toll_minor": int(c.get("toll_minor", 0) or 0),
                    "standing_delta": int(c.get("standing_delta", 0) or 0),
                    "fail_standing_delta": int(c.get("fail_standing_delta", 0) or 0),
                    "faction_id": str(c.get("faction_id") or data.get("faction_id") or "").strip().lower() or None,
                    "stand_down_source": bool(c.get("stand_down_source", False)),
                    "outcome_text": str(c.get("outcome_text") or "").strip(),
                    "fail_text": str(c.get("fail_text") or "").strip(),
                })
            elif str(c).strip():
                structured_choices.append({
                    "id": f"choice_{idx + 1}",
                    "label": str(c).strip(),
                })
        timeout_s = float(data.get("timeout_s", 180.0) or 180.0)
        enc_kind = str(data.get("encounter_kind") or "DIRECTOR_CUSTOM").strip().upper()
        faction_id = str(data.get("faction_id") or "ceres_combine").strip().lower()
        source_eid = str(data.get("source_entity_id") or "").strip() or None
        make_interactive = bool(structured_choices) or bool(data.get("interactive", False))

        for r_sid in recipients:
            dist_m, delay_s, delay_ns = 0.0, 0.0, 0
            if respect_lt:
                ld = self.world.comms.light_delay_between(speaker, r_sid, now_ns)
                if ld is not None:
                    dist_m, delay_s = ld
                    delay_ns = light_delay_ns(dist_m)
            msg = CommsMessage(
                msg_id=f"msg_gm_{uuid.uuid4().hex[:9]}",
                ship_id=r_sid,
                sender_id=_safe_slug(speaker, "director_comms"),
                target_id=r_sid,
                kind="HAIL",
                body=formatted_body,
                sent_epoch_ns=now_ns,
                deliver_epoch_ns=now_ns + delay_ns,
                distance_m=dist_m,
                one_way_delay_s=delay_s,
                status="DELIVERED" if delay_ns == 0 else "QUEUED_IN_TRANSIT",
                delivered_ns=now_ns if delay_ns == 0 else None,
                principal_id=admin_principal_id,
                auto_reply_sent=True,
            )
            self.world.comms.messages.append(msg)
            delivered_msgs.append(msg.to_dict())
            if make_interactive and hasattr(self.world.comms, "queue_interactive_hail"):
                h_choices = structured_choices or [{"id": "ack", "label": "Acknowledge Transmission"}]
                h_res = self.world.comms.queue_interactive_hail(
                    ship_id=r_sid,
                    sender=speaker,
                    text=text,
                    choices=h_choices,
                    now_ns=now_ns,
                    faction_id=faction_id,
                    encounter_kind=enc_kind,
                    timeout_s=timeout_s,
                    respect_light_delay=respect_lt,
                    light_source_id=source_eid or speaker,
                    source_entity_id=source_eid,
                    principal_id=admin_principal_id,
                )
                if h_res.get("ok") and isinstance(h_res.get("hail"), dict):
                    created_hails.append(h_res["hail"])

        self._record_audit(
            principal_id=admin_principal_id,
            action="inject_hail",
            target_id=target_ship,
            summary=f"Transmitted hail from '{speaker}' to {', '.join(recipients)} ({'LT-delayed' if respect_lt else 'immediate'}).",
            payload={"speaker": speaker, "recipients": recipients, "text": text, "choices": choice_labels},
        )
        return 200, {"ok": True, "action_kind": "radio_hail", "messages": delivered_msgs, "hails": created_hails}

    def inject_fault(self, data: dict[str, Any], *, admin_principal_id: str = "acc_admin") -> tuple[int, dict[str, Any]]:
        from ..universe.trade import COMMODITY_SPECS

        target_type = str(data.get("target_type") or "ship").strip().lower()
        fault_kind = str(data.get("fault_kind") or "thermal_spike").strip().lower()
        severity = max(0.05, min(1.0, float(data.get("severity", 0.5))))

        if target_type == "station":
            if fault_kind not in VALID_STATION_FAULTS:
                return 400, {"ok": False, "error": f"invalid_station_fault:{fault_kind}"}
            st_id = str(data.get("station_id") or "").strip()
            if st_id not in self.world.catalogue.stations:
                return 404, {"ok": False, "error": f"unknown_station:{st_id}"}
            comm_id = str(data.get("commodity_id") or "main_fuel_kg").strip()
            if comm_id not in COMMODITY_SPECS:
                return 400, {"ok": False, "error": f"unknown_commodity:{comm_id}"}
            spec = COMMODITY_SPECS[comm_id]
            slot = self.world.trade.inventory.get((st_id, comm_id))
            before_m = slot.quantity_minor if slot is not None else 0
            if fault_kind == "station_shortage":
                rem_frac = max(0.0, min(0.8, 1.0 - severity))
                new_m = int(round(before_m * rem_frac))
            else:
                new_m = max(before_m, int(spec.target_stock_minor))
            self.world.trade.set_station_stock_minor(st_id, comm_id, new_m)
            self._record_audit(
                principal_id=admin_principal_id,
                action=f"fault_{fault_kind}",
                target_id=st_id,
                summary=f"Station '{st_id}' {comm_id}: {before_m / 1000.0:.1f} -> {new_m / 1000.0:.1f} (conserved baseline).",
                payload={"station_id": st_id, "commodity_id": comm_id, "before_minor": before_m, "after_minor": new_m},
            )
            return 200, {
                "ok": True,
                "target_type": "station",
                "station_id": st_id,
                "commodity_id": comm_id,
                "fault_kind": fault_kind,
                "before_units": round(before_m / 1000.0, 2),
                "after_units": round(new_m / 1000.0, 2),
            }

        # Ship fault injection / clearing
        if fault_kind not in VALID_SHIP_FAULTS:
            return 400, {"ok": False, "error": f"invalid_ship_fault:{fault_kind}"}
        sid = str(data.get("ship_id") or "hesper_01").strip()
        node = self.world.scheduler.nodes.get(sid)
        if node is None:
            return 404, {"ok": False, "error": f"unknown_ship:{sid}"}
        eng = node.engineering

        if fault_kind == "thermal_spike":
            delta_k = 140.0 + 380.0 * severity
            eng.temp_k = min(eng.t_destroy_k - 35.0, eng.temp_k + delta_k)
            if eng.temp_k >= eng.t_trip_k:
                eng.thermal_tripped = True
            detail = f"Thermal spike +{delta_k:.0f} K (temp={eng.temp_k:.1f} K, tripped={eng.thermal_tripped})"
        elif fault_kind == "reactor_degrade":
            factor = max(0.25, 1.0 - 0.55 * severity)
            eng.reactor_power_w = max(25_000.0, round(eng.reactor_power_w * factor, 1))
            eng.battery_j = round(eng.battery_j * factor, 1)
            detail = f"Reactor Bank B degraded (output={eng.reactor_power_w / 1000.0:.0f} kW, battery={100.0 * eng.battery_j / max(1.0, eng.battery_cap_j):.0f}%)"
        elif fault_kind == "hull_breach":
            leak_rate = round(0.0004 + 0.0020 * severity, 6)
            eng.o2_leak_kg_s = round(eng.o2_leak_kg_s + leak_rate, 6)
            eng.hull_integrity = max(0.15, round(eng.hull_integrity - 0.25 * severity, 3))
            detail = f"Micro-meteoroid breach (hull={eng.hull_integrity:.2f}, O2 leak={eng.o2_leak_kg_s * 3600.0:.2f} kg/h)"
        elif fault_kind == "coolant_leak":
            eng.radiator_deployed = False
            eng.temp_k = min(eng.t_trip_k - 10.0, max(eng.temp_k, eng.t_warn_k + 40.0 * severity))
            detail = f"Coolant loop leak & radiator retraction (temp={eng.temp_k:.1f} K)"
        elif fault_kind == "hud_emp_blackout":
            eng.battery_j = max(0.0, round(eng.battery_cap_j * 0.08, 1))
            rec_emp = self.world.runtime.registry.get(sid)
            if rec_emp is not None and hasattr(rec_emp.actor, "systems"):
                rec_emp.actor.systems.hud_bus_online = False
            if hasattr(self.world.autonomy, "hard_cut"):
                try:
                    self.world.autonomy.hard_cut(sid, principal_id=admin_principal_id, reason="director_emp_blackout")
                except Exception:
                    pass
            detail = "EMP bus transient (HUD bus tripped, battery 8%, active autopilot placed in safe HOLD — recover via ShipOS `breaker hud reset`)"
        elif fault_kind == "fuel_leak":
            loss_kg = round(eng.main_fuel_kg * (0.15 + 0.45 * severity), 2)
            eng.main_fuel_kg = max(0.0, round(eng.main_fuel_kg - loss_kg, 3))
            detail = f"Main tank feedline leak (-{loss_kg:.1f} kg -> {eng.main_fuel_kg:.1f} kg remaining)"
        elif fault_kind == "radiation_storm":
            dose_msv = round(45.0 + 195.0 * severity, 1)
            eng.radiation_dose_msv = round(float(getattr(eng, "radiation_dose_msv", 0.0)) + dose_msv, 2)
            if hasattr(self.world, "crew_ops") and hasattr(self.world.crew_ops, "rosters"):
                for m in self.world.crew_ops.rosters.get(sid, ()):
                    if getattr(m, "active", True) and eng.radiation_dose_msv >= 150.0:
                        m.medical_state = "RADIATION_SICKNESS"
            detail = f"Solar particle radiation storm (+{dose_msv:.1f} mSv -> {eng.radiation_dose_msv:.1f} mSv cumulative; seek clinic decontamination)"
        elif fault_kind == "he3_pellet_depletion":
            cur_he3 = float(getattr(eng, "fusion_pellets_kg", 12.0))
            loss_he3 = round(cur_he3 * (0.35 + 0.50 * severity), 3)
            eng.fusion_pellets_kg = max(0.05, round(cur_he3 - loss_he3, 3))
            detail = f"D-He3 fusion pellet injector loss (-{loss_he3:.2f} kg -> {eng.fusion_pellets_kg:.2f} kg remaining)"
        else:  # clear_all_faults
            from ..universe.propulsion import starter_engineering_specs_for_drive

            base_specs = starter_engineering_specs_for_drive(node.profile.profile_id)
            eng.temp_k = 310.0
            eng.thermal_tripped = False
            eng.cooldown_s = 0.0
            eng.radiator_deployed = True
            eng.o2_leak_kg_s = 0.0
            eng.o2_kg = eng.o2_cap_kg
            eng.hull_integrity = 1.0
            eng.wear = 0.0
            eng.radiation_dose_msv = 0.0
            eng.structural_fatigue = 0.0
            eng.fusion_pellets_kg = float(getattr(eng, "fusion_pellets_cap_kg", 12.0))
            eng.battery_j = eng.battery_cap_j
            eng.reactor_power_w = float(base_specs.get("reactor_power_w", max(500_000.0, eng.reactor_power_w)))
            eng.crew_stress = 0.0
            eng.g_loc_active = False
            rec_clr = self.world.runtime.registry.get(sid)
            if rec_clr is not None and hasattr(rec_clr.actor, "systems"):
                rec_clr.actor.systems.hud_bus_online = True
            detail = "Cleared all ship faults (hull 100%, HUD bus online, O2 leak sealed, thermal 310 K, radiation 0 mSv, He-3 topped, battery & reactor nominal)"

        self.world.sync_ship_actors_from_nodes(ship_ids={sid})
        self._record_audit(
            principal_id=admin_principal_id,
            action=f"fault_{fault_kind}",
            target_id=sid,
            summary=f"Ship '{sid}': {detail}.",
            payload={"ship_id": sid, "fault_kind": fault_kind, "severity": severity},
        )
        return 200, {
            "ok": True,
            "target_type": "ship",
            "ship_id": sid,
            "fault_kind": fault_kind,
            "detail": detail,
            "engineering": eng.to_dict(),
        }

    def npc_or_clock_order(self, data: dict[str, Any], *, admin_principal_id: str = "acc_admin") -> tuple[int, dict[str, Any]]:
        order_kind = str(data.get("order_kind") or "retask_npc").strip().lower()
        now_ns = int(self.world.runtime.clock.sim_time_ns)

        if order_kind == "clock":
            act = str(data.get("clock_action") or "set_rate").strip().lower()
            rt = self.world.runtime
            if act == "pause" or (act == "set_rate" and int(data.get("rate_num", 1)) == 0):
                if rt.lifecycle != "PAUSED":
                    rt.pause(principal_id=admin_principal_id)
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="clock_pause",
                    target_id="shared_clock",
                    summary="Paused shared universe clock (0x).",
                )
                return 200, {"ok": True, "lifecycle": rt.lifecycle, "clock": rt.clock.snapshot_dict()}
            rate_num = int(data.get("rate_num", 1))
            if rt.lifecycle == "PAUSED":
                rt.resume(rate_num=max(1, rate_num), rate_den=1, principal_id=admin_principal_id)
            else:
                res = rt.set_shared_rate(rate_num, 1, principal_id=admin_principal_id)
                if res.get("status") != "accepted":
                    return 400, {"ok": False, **res}
            self._record_audit(
                principal_id=admin_principal_id,
                action="clock_rate",
                target_id="shared_clock",
                summary=f"Set shared universe clock rate to {rate_num}x.",
                payload={"rate_num": rate_num},
            )
            return 200, {"ok": True, "lifecycle": rt.lifecycle, "clock": rt.clock.snapshot_dict()}

        # NPC or GM-spawned entity retasking
        eid = str(data.get("entity_id") or data.get("ship_id") or "").strip()
        task = str(data.get("task") or "hold_orbit").strip().lower()

        if eid in self.spawned_entities:
            node = self.world.scheduler.nodes.get(eid)
            meta = self.spawned_entities[eid]
            if node is None:
                self.spawned_entities.pop(eid, None)
                return 404, {"ok": False, "error": f"unknown_entity:{eid}"}
            if task == "despawn":
                self._set_transponder_visibility(eid, False)
                self.world.scheduler.nodes.pop(eid, None)
                self.world.runtime.registry._records.pop(eid, None)
                self.spawned_entities.pop(eid, None)
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="despawn_entity",
                    target_id=eid,
                    summary=f"Despawned GM entity '{eid}'.",
                )
                return 200, {"ok": True, "entity_id": eid, "task": "despawned"}
            if task == "set_transponder":
                pub = bool(data.get("broadcast_transponder", not meta.get("broadcast_transponder", False)))
                meta["broadcast_transponder"] = pub
                self._set_transponder_visibility(eid, pub)
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="toggle_transponder",
                    target_id=eid,
                    summary=f"Set '{eid}' transponder to {'PUBLIC (OBSERVER visible)' if pub else 'DARK (strict A21 FoW)'}.",
                )
                return 200, {"ok": True, "entity_id": eid, "broadcast_transponder": pub}
            if task == "intercept_ship":
                tgt_sid = str(data.get("target_ship_id") or "hesper_01").strip()
                tgt_n = self.world.scheduler.nodes.get(tgt_sid)
                if tgt_n is None or tgt_n.primary_body_id != node.primary_body_id:
                    return 400, {"ok": False, "error": f"target_not_in_same_soi:{tgt_sid}"}
                spd = max(5.0, min(400.0, float(data.get("closing_mps", 45.0))))
                dir_to = normalize(sub(tgt_n.position_m, node.position_m), fallback=(1.0, 0.0, 0.0))
                node.velocity_mps = add(tgt_n.velocity_mps, scale(dir_to, spd))
                node.fidelity = "POWERED"
                meta["order"] = f"INTERCEPT:{tgt_sid}"
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="retask_intercept",
                    target_id=eid,
                    summary=f"Ordered '{eid}' to intercept '{tgt_sid}' at +{spd:.0f} m/s closing.",
                )
                return 200, {"ok": True, "entity_id": eid, "order": meta["order"], "velocity_mps": _r3(node.velocity_mps, 2)}
            # Default: hold circular Keplerian orbit
            body_obj = self.world.catalogue.bodies.get(node.primary_body_id)
            r_mag = max(1.0, norm(node.position_m))
            v_circ = math.sqrt(float(body_obj.gm_m3_s2) / r_mag) if (body_obj and float(body_obj.gm_m3_s2) > 0) else 0.0
            r_xy = max(1.0, math.hypot(node.position_m[0], node.position_m[1]))
            node.velocity_mps = (-v_circ * (node.position_m[1] / r_xy), v_circ * (node.position_m[0] / r_xy), 0.0)
            node.fidelity = "COAST_ANALYTIC"
            meta["order"] = "HOLD_ORBIT"
            self._record_audit(
                principal_id=admin_principal_id,
                action="retask_hold_orbit",
                target_id=eid,
                summary=f"Placed '{eid}' into circular station-keeping orbit ({v_circ:.1f} m/s).",
            )
            return 200, {"ok": True, "entity_id": eid, "order": "HOLD_ORBIT"}

        # Logistics NPC freighter retasking
        if self.world.logistics is not None and eid in self.world.logistics.npc_ships:
            nrec = self.world.logistics.npc_ships[eid]
            node = self.world.scheduler.nodes.get(eid)
            dest_st = str(data.get("station_id") or nrec.current_station_id or nrec.home_station_id).strip()
            if dest_st not in self.world.catalogue.stations:
                return 400, {"ok": False, "error": f"unknown_station:{dest_st}"}
            # Safely release any active contract cargo/escrow before retasking!
            self.world.logistics._abort_active_contract(nrec, epoch_ns=now_ns, reason="director_retask")
            self.world.logistics._safe_undock_to_staging(nrec, dest_st, now_ns)
            nrec.current_station_id = dest_st
            nrec.dest_station_id = None
            nrec.status = "IDLE"
            nrec.next_action_ns = now_ns + (900 * 1_000_000_000 if task == "hold_station" else 60 * 1_000_000_000)
            self._record_audit(
                principal_id=admin_principal_id,
                action="retask_logistics_npc",
                target_id=eid,
                summary=f"Retasked NPC freighter '{eid}' to station-keep at '{dest_st}' (cargo/reservations cleanly released).",
                payload={"station_id": dest_st, "task": task},
            )
            return 200, {
                "ok": True,
                "entity_id": eid,
                "station_id": dest_st,
                "status": nrec.status,
                "position_m": _r3(node.position_m, 1) if node else [0.0, 0.0, 0.0],
            }

        return 404, {"ok": False, "error": f"unknown_npc_or_spawned_entity:{eid}"}

    def manage_bookmark(self, data: dict[str, Any], *, admin_principal_id: str = "acc_admin") -> tuple[int, dict[str, Any]]:
        from ..universe.ceres_world import (
            AUTONOMY_CONFIG_KEY,
            COMMS_CONFIG_KEY,
            LOGISTICS_CONFIG_KEY,
            SERVICES_CONFIG_KEY,
            resolve_catalogue_from_config,
        )
        from ..universe.auth import AuthService
        from ..universe.autonomy import AutonomyController
        from ..universe.comms import CommsRelayService
        from ..universe.npc_logistics import NpcLogisticsDirector
        from ..universe.recovery import OutageRecoveryManager
        from ..universe.scheduler import HybridPropagationScheduler
        from ..universe.trade import PhysicalTradeEngine

        action = str(data.get("action") or "create").strip().lower()
        bdir = self._bookmark_dir()

        if action == "list":
            return 200, {"ok": True, "bookmarks": self._list_bookmarks()}

        if action == "create":
            label = str(data.get("label") or "GM Set-Piece Checkpoint").strip()[:64]
            bm_id = f"bm_{int(time.time())}_{_safe_slug(label, 'snap')[:18]}_{uuid.uuid4().hex[:4]}"
            db_dst = bdir / f"{bm_id}.db"
            meta_dst = bdir / f"{bm_id}.json"

            self._sync_director_meta_to_config()
            self.world.persist(clean_shutdown=False, create_checkpoint=True)
            bak_info = self.world.store.backup_to(db_dst)

            sim_s = round(int(self.world.runtime.clock.sim_time_ns) / 1_000_000_000.0, 2)
            meta = {
                "bookmark_id": bm_id,
                "label": label,
                "created_utc": _utc_iso(),
                "sim_time_s": sim_s,
                "epoch": self.world.runtime.epoch,
                "principal_id": admin_principal_id,
                "size_bytes": int(bak_info.get("size_bytes", db_dst.stat().st_size)),
            }
            meta_dst.write_text(json.dumps(meta, indent=2), encoding="utf-8")

            # Prune oldest bookmarks beyond MAX_DIRECTOR_BOOKMARKS to protect disk space
            all_bms = self._list_bookmarks()
            for old in all_bms[MAX_DIRECTOR_BOOKMARKS:]:
                oid = old.get("bookmark_id")
                if oid:
                    (bdir / f"{oid}.db").unlink(missing_ok=True)
                    (bdir / f"{oid}.json").unlink(missing_ok=True)

            self._record_audit(
                principal_id=admin_principal_id,
                action="bookmark_create",
                target_id=bm_id,
                summary=f"Saved SQLite rollback bookmark '{label}' ({bm_id}) at T+{sim_s:.1f}s.",
                payload=meta,
            )
            return 200, {"ok": True, "bookmark": meta, "bookmarks": self._list_bookmarks()}

        if action == "delete":
            bm_id = _safe_slug(str(data.get("bookmark_id") or ""), "")
            if not bm_id:
                return 400, {"ok": False, "error": "bookmark_id_required"}
            db_dst = bdir / f"{bm_id}.db"
            meta_dst = bdir / f"{bm_id}.json"
            if not db_dst.is_file() and not meta_dst.is_file():
                return 404, {"ok": False, "error": f"unknown_bookmark:{bm_id}"}
            db_dst.unlink(missing_ok=True)
            meta_dst.unlink(missing_ok=True)
            self._record_audit(
                principal_id=admin_principal_id,
                action="bookmark_delete",
                target_id=bm_id,
                summary=f"Deleted rollback bookmark '{bm_id}'.",
            )
            return 200, {"ok": True, "deleted": bm_id, "bookmarks": self._list_bookmarks()}

        if action == "restore":
            bm_id = _safe_slug(str(data.get("bookmark_id") or ""), "")
            db_src = bdir / f"{bm_id}.db"
            if not bm_id or not db_src.is_file():
                return 404, {"ok": False, "error": f"unknown_bookmark:{bm_id}"}

            uid = self.world.runtime.universe_id
            self.world.store._before_save_hook = None
            self.world.store._in_tx_save_hook = None

            src_conn = sqlite3.connect(str(db_src))
            try:
                src_conn.backup(self.world.store.conn)
            finally:
                src_conn.close()

            meta_row = self.world.store.get_universe_metadata(uid)
            cfg = json.loads(str(meta_row.get("config_json") or "{}"))
            cat = resolve_catalogue_from_config(cfg)
            rt = self.world.store.load_runtime(
                uid,
                expected_catalogue_hash=cat.catalogue_hash,
                require_recovery_if_unclean=False,
            )
            if rt.lifecycle == "READY":
                rt.start()

            auth = AuthService(self.world.store, rt)
            sched = HybridPropagationScheduler(cat)
            autonomy = AutonomyController(cat, sched, store=self.world.store, universe_id=uid)
            if isinstance(rt.config.get(AUTONOMY_CONFIG_KEY), dict):
                autonomy.restore_state(rt.config[AUTONOMY_CONFIG_KEY])
            services = PhysicalTradeEngine.from_saved(
                cat, sched, universe_id=uid, saved=rt.config.get(SERVICES_CONFIG_KEY)
            )
            comms = CommsRelayService(cat, sched, auth=auth, universe_id=uid)
            if isinstance(rt.config.get(COMMS_CONFIG_KEY), dict):
                comms.restore_state(rt.config[COMMS_CONFIG_KEY])
            logistics = NpcLogisticsDirector.from_saved(
                cat, sched, services, registry=rt.registry, universe_id=uid, saved=rt.config.get(LOGISTICS_CONFIG_KEY)
            )

            self.world.runtime = rt
            self.world.catalogue = cat
            self.world.auth = auth
            self.world.scheduler = sched
            self.world.autonomy = autonomy
            self.world.services = services
            self.world.trade = services
            self.world.comms = comms
            self.world.logistics = logistics
            self.world.recovery = OutageRecoveryManager(
                self.world.store, uid, expected_catalogue_hash=cat.catalogue_hash
            )
            self.world._bind_callbacks()
            for sid_n, n_obj in list(self.world.scheduler.nodes.items()):
                if sid_n not in self.world.runtime.registry._records:
                    self.world.runtime.spawn_ship(
                        sid_n,
                        "corvette_escort",
                        owner_account_id="acc_captain",
                        position_m=list(n_obj.position_m),
                        velocity_mps=list(n_obj.velocity_mps),
                        frame_id=n_obj.frame_id,
                        drive_profile=n_obj.profile.profile_id,
                    )
            self.world.sync_ship_actors_from_nodes()
            self._restore_persisted_director_meta()

            if self.on_world_rebound is not None:
                self.on_world_rebound()

            entry = self._record_audit(
                principal_id=admin_principal_id,
                action="bookmark_restore",
                target_id=bm_id,
                summary=f"Rolled universe back to SQLite bookmark '{bm_id}' (T+{int(rt.clock.sim_time_ns) / 1e9:.1f}s).",
            )
            return 200, {
                "ok": True,
                "restored_bookmark_id": bm_id,
                "epoch": rt.epoch,
                "sim_time_s": entry["sim_time_s"],
                "bookmarks": self._list_bookmarks(),
            }

        return 400, {"ok": False, "error": f"invalid_bookmark_action:{action}"}


class SimulationLiveDirector:
    """Authoritative Game Master controller for a standalone `Simulation` (multi-crew or `/creator` rehearsal)."""

    def __init__(
        self,
        sim: Simulation,
        *,
        mode_label: str = "standalone_simulation",
        allow_scenario_switch: bool = False,
        on_sim_replaced: Callable[[Simulation], None] | None = None,
    ) -> None:
        self.sim = sim
        self.mode_label = str(mode_label)
        self.allow_scenario_switch = bool(allow_scenario_switch)
        self.on_sim_replaced = on_sim_replaced
        self.paused: bool = False
        self.bookmarks: dict[str, dict[str, Any]] = {}
        self.audit_log: deque[dict[str, Any]] = deque(maxlen=MAX_AUDIT_ENTRIES)
        self._event_seq: int = 0

    def _record_audit(
        self,
        *,
        principal_id: str,
        action: str,
        target_id: str | None,
        summary: str,
    ) -> dict[str, Any]:
        self._event_seq += 1
        entry = {
            "event_seq": self._event_seq,
            "utc": _utc_iso(),
            "sim_time_s": round(self.sim.tick * DT, 2),
            "tick": int(self.sim.tick),
            "principal_id": str(principal_id or "admin"),
            "action": str(action),
            "target_id": target_id or "--",
            "summary": str(summary),
        }
        self.audit_log.append(entry)
        return entry

    def _refresh_all(self) -> None:
        for s in self.sim.ships.values():
            s.refresh_tracks(
                self.sim.tick,
                self.sim.contacts,
                self.sim.ships.values(),
                self.sim.countermeasures,
                self.sim.gravity_sources,
                probes=self.sim.probes,
            )

    def get_state(self) -> dict[str, Any]:
        bodies_out = [
            {
                "body_id": g.id,
                "name": g.id.replace("_", " ").title(),
                "parent_id": None,
                "radius_m": round(float(g.radius_m), 1),
                "gm_m3_s2": float(g.mu),
                "position_sol_m": _r3(g.position_m, 1),
            }
            for g in self.sim.gravity_sources
        ]

        player_ships: list[dict[str, Any]] = []
        for sid, ship in self.sim.ships.items():
            sys_s = ship.systems
            comp_m = ship.compartments.summary_metrics()
            subs = {k: {"health": round(n.health, 2), "status": n.status} for k, n in ship.subsystems.nodes.items()}
            player_ships.append({
                "ship_id": sid,
                "hull_id": sys_s.hull_id,
                "owner_account_id": ship.faction,
                "drive_profile": "standalone_torch",
                "fidelity": "DOCKED" if ship.docking.latched else "POWERED",
                "primary_body_id": self.sim.sector_id,
                "docked_station_id": ship.docking.berth.id if (ship.docking.latched and ship.docking.berth) else None,
                "docked_berth_id": ship.docking.berth.id if (ship.docking.latched and ship.docking.berth) else None,
                "position_m": _r3(ship.motion.position, 1),
                "velocity_mps": _r3(ship.motion.velocity, 2),
                "position_sol_m": _r3(ship.motion.position, 1),
                "main_fuel_kg": round(float(sys_s.main_fuel_kg), 1),
                "main_fuel_cap_kg": round(float(sys_s.main_fuel_cap_kg), 1),
                "rcs_fuel_kg": round(float(sys_s.rcs_fuel_kg), 1),
                "temp_k": round(float(sys_s.heatsink_temp_k), 1),
                "drive_temp_k": round(float(sys_s.drive_temp_k), 1),
                "t_trip_k": round(float(sys_s.heatsink_max_k), 1),
                "thermal_tripped": float(sys_s.heatsink_temp_k) >= float(sys_s.heatsink_max_k) * 0.95,
                "radiator_deployed": bool(sys_s.radiator_deployed),
                "hud_bus_online": bool(sys_s.hud_bus_online),
                "bank_b_status": sys_s.banks["b"].status if "b" in sys_s.banks else "NOMINAL",
                "breach_count": int(comp_m.get("breach_count", 0)),
                "vacuum_count": int(comp_m.get("vacuum_count", 0)),
                "hull_integrity": round(sum(n.health for n in ship.subsystems.nodes.values()) / max(1, len(ship.subsystems.nodes)), 3),
                "subsystems": subs,
                "iff_mode": ship.iff_mode,
                "assist_mode": ship.assist.mode,
            })

        stations_out: list[dict[str, Any]] = []
        spawned_list: list[dict[str, Any]] = []
        for c in self.sim.contacts:
            if c.get("kind") == "berth":
                stations_out.append({
                    "station_id": c["id"],
                    "name": c["id"].replace("_", " ").title(),
                    "parent_body_id": self.sim.sector_id,
                    "public_visible": True,
                    "position_bci_m": _r3(c["position_m"], 1),
                    "position_sol_m": _r3(c["position_m"], 1),
                    "port_count": 1,
                    "occupied_berths": [],
                    "stocks": {},
                })
            else:
                spawned_list.append({
                    "entity_id": c["id"],
                    "kind": c.get("kind", "contact"),
                    "label": c["id"].replace("_", " ").title(),
                    "hull_id": c.get("hull_id", "morrigan_patrol"),
                    "faction": "hostile" if c.get("hostile") else "neutral",
                    "hostile": bool(c.get("hostile", False)),
                    "ai_profile": c.get("ai_profile"),
                    "broadcast_transponder": not bool(c.get("anonymous_until_tracked", False)),
                    "primary_body_id": self.sim.sector_id,
                    "fidelity": "ACTIVE",
                    "position_m": _r3(c["position_m"], 1),
                    "velocity_mps": _r3(c.get("velocity_mps", [0, 0, 0]), 2),
                    "position_sol_m": _r3(c["position_m"], 1),
                    "order": c.get("ai_profile") or "DRIFT",
                })

        bm_list = sorted(
            [
                {k: v for k, v in bm.items() if k != "ckpt"}
                for bm in self.bookmarks.values()
            ],
            key=lambda d: str(d.get("created_utc", "")),
            reverse=True,
        )

        return {
            "ok": True,
            "mode": self.mode_label,
            "allow_scenario_switch": self.allow_scenario_switch,
            "universe_id": self.sim.fixture,
            "title": self.sim.manifest.get("title", self.sim.fixture),
            "lifecycle": "PAUSED" if self.paused else ("FINISHED" if self.sim.finished else "RUNNING"),
            "clock": {
                "tick_index": int(self.sim.tick),
                "sim_time_s": round(self.sim.tick * DT, 2),
                "paused": self.paused,
                "effective_rate": 0.0 if self.paused else 1.0,
                "rate": {"num": 0 if self.paused else 1, "den": 1},
            },
            "allowed_rates": [0, 1],
            "bodies": bodies_out,
            "stations": stations_out,
            "player_ships": player_ships,
            "npc_ships": [],
            "npc_total_count": 0,
            "spawned_contacts": spawned_list,
            "active_hail": copy.deepcopy(self.sim.narrative.active_hail),
            "narrative_flags": copy.deepcopy(self.sim.narrative.flags),
            "reputation": copy.deepcopy(self.sim.narrative.reputation),
            "active_contracts": list(self.sim.primary_ship.sector.contracts.values()) if hasattr(self.sim.primary_ship.sector, "contracts") and isinstance(self.sim.primary_ship.sector.contracts, dict) else [],
            "commodities": [],
            "ledger_ok": True,
            "bookmarks": bm_list,
            "audit_log": list(reversed(self.audit_log))[:50],
        }

    def spawn_entity(self, data: dict[str, Any], *, admin_principal_id: str = "admin") -> tuple[int, dict[str, Any]]:
        kind = str(data.get("entity_kind") or "pirate_ambush").strip().lower()
        raw_id = _safe_slug(str(data.get("entity_id") or f"gm_{kind[:6]}_{uuid.uuid4().hex[:4]}"), "gm_contact")
        if any(c["id"] == raw_id for c in self.sim.contacts) or raw_id in self.sim.ships:
            return 409, {"ok": False, "error": f"entity_id_exists:{raw_id}"}

        placement = str(data.get("placement_mode") or "relative_ship").strip().lower()
        bearing_rad = math.radians(float(data.get("bearing_deg", 0.0)))
        closing_mps = float(data.get("closing_mps", 0.0))
        ref_sid = str(data.get("reference_ship_id") or self.sim.primary_ship_id).strip()
        ref_ship = self.sim.ships.get(ref_sid) or self.sim.primary_ship

        if placement == "coordinates" and isinstance(data.get("position_m"), list) and len(data["position_m"]) == 3:
            pos_m = [float(x) for x in data["position_m"]]
            vel_m = [float(x) for x in (data.get("velocity_mps") or [0.0, 0.0, 0.0])]
        else:
            # In standalone sectors, interpret distance_km smoothly (min 250 m)
            dist_m = max(250.0, float(data.get("distance_km", 4.0)) * 1000.0)
            offset_dir = (math.cos(bearing_rad), math.sin(bearing_rad), 0.0)
            pos_m = list(add(ref_ship.motion.position, scale(offset_dir, dist_m)))
            vel_m = list(add(ref_ship.motion.velocity, scale(offset_dir, -closing_mps)))

        for s in self.sim.ships.values():
            if norm(sub(tuple(pos_m), s.motion.position)) < 60.0:
                return 400, {"ok": False, "error": f"spawn_clearance_violation_near:{s.ship_id}"}

        hostile = (kind == "pirate_ambush") if "hostile" not in data else bool(data.get("hostile"))
        c_kind = "ship" if kind in ("pirate_ambush", "patrol_escort", "distress_vessel", "npc_freighter", "player_ship") else "salvage"
        ai_prof = "raider_expanse" if hostile else ("escort_friendly" if kind == "patrol_escort" else None)
        dark = not bool(data.get("broadcast_transponder", kind != "pirate_ambush"))

        c_spec: dict[str, Any] = {
            "id": raw_id,
            "kind": c_kind,
            "hull_id": str(data.get("hull_id") or "morrigan_patrol"),
            "position_m": pos_m,
            "velocity_mps": vel_m,
            "hostile": hostile,
            "emission": 0.45 if dark else 1.4,
            "anonymous_until_tracked": dark,
            "cm_ammo": 4 if hostile else 0,
            "pd_ammo": 24 if ai_prof else 0,
        }
        if ai_prof:
            c_spec["ai_profile"] = ai_prof
            if ai_prof == "escort_friendly":
                c_spec["escort_target_id"] = ref_ship.ship_id

        built = self.sim._build_contact(c_spec, len(self.sim.contacts) + 1)
        if "subsystems" not in built and c_kind == "ship":
            built["subsystems"] = SubsystemSet(seed=self.sim.seed + len(self.sim.contacts))
        self.sim.contacts.append(built)
        self._refresh_all()

        self._record_audit(
            principal_id=admin_principal_id,
            action="spawn_contact",
            target_id=raw_id,
            summary=f"Spawned {kind} '{raw_id}' (hostile={hostile}, dark={dark}) at {_r3(pos_m, 0)} m.",
        )
        return 200, {
            "ok": True,
            "entity_id": raw_id,
            "entity_kind": kind,
            "position_m": _r3(pos_m, 1),
            "hostile": hostile,
            "broadcast_transponder": not dark,
        }

    def inject_hail_or_contract(self, data: dict[str, Any], *, admin_principal_id: str = "admin") -> tuple[int, dict[str, Any]]:
        speaker = str(data.get("speaker") or "DIRECTOR COMMS").strip()
        text = str(data.get("text") or data.get("body") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "hail_text_required"}

        raw_choices = data.get("choices") if isinstance(data.get("choices"), list) else []
        choices: list[dict[str, Any]] = []
        for idx, ch in enumerate(raw_choices[:4]):
            if isinstance(ch, dict) and str(ch.get("label") or "").strip():
                choices.append({
                    "id": validate_identifier(str(ch.get("id") or f"gm_choice_{idx + 1}"), "choice_id"),
                    "label": str(ch["label"]).strip(),
                    "effects": copy.deepcopy(ch.get("effects") or {}),
                })
            elif isinstance(ch, str) and ch.strip():
                choices.append({
                    "id": f"gm_choice_{idx + 1}",
                    "label": ch.strip(),
                    "effects": {},
                })

        hid = f"gm_hail_{self.sim.tick}_{uuid.uuid4().hex[:5]}"
        if not choices:
            self.sim.narrative._record_history({
                "id": hid,
                "sender": speaker,
                "text": text,
                "tick": int(self.sim.tick),
                "choice": None,
            })
            for s in self.sim.ships.values():
                s.add_alert(self.sim.tick, "INFO", "hail_received", f"HAIL [{speaker}]: {text}")
        else:
            t_ticks = max(1800, int(data.get("timeout_ticks", 2700)))
            hcfg = {
                "id": hid,
                "sender": speaker,
                "faction": str(data.get("faction") or "coalition_navy"),
                "text": text,
                "trigger": {"tick_gte": int(self.sim.tick)},
                "timeout_ticks": t_ticks,
                "timeout_choice": choices[0]["id"],
                "choices": choices,
            }
            self.sim.narrative.hails_cfg.append(hcfg)
            if self.sim.narrative.active_hail is None:
                self.sim.narrative.step(self.sim.tick, self.sim.ships, self.sim.contacts, self.sim, [])

        self._record_audit(
            principal_id=admin_principal_id,
            action="inject_hail",
            target_id=hid,
            summary=f"Injected live hail '{hid}' from '{speaker}' ({len(choices)} choices).",
        )
        return 200, {"ok": True, "hail_id": hid, "active_hail": copy.deepcopy(self.sim.narrative.active_hail)}

    def inject_fault(self, data: dict[str, Any], *, admin_principal_id: str = "admin") -> tuple[int, dict[str, Any]]:
        fault_kind = str(data.get("fault_kind") or "thermal_spike").strip().lower()
        if fault_kind not in VALID_SHIP_FAULTS:
            return 400, {"ok": False, "error": f"invalid_ship_fault:{fault_kind}"}
        sid = str(data.get("ship_id") or self.sim.primary_ship_id).strip()
        ship = self.sim.ships.get(sid)
        if ship is None:
            return 404, {"ok": False, "error": f"unknown_ship:{sid}"}
        severity = max(0.05, min(1.0, float(data.get("severity", 0.5))))
        sys_s = ship.systems

        if fault_kind == "thermal_spike":
            delta_k = 90.0 + 180.0 * severity
            sys_s.heatsink_temp_k = min(sys_s.heatsink_max_k + 40.0, sys_s.heatsink_temp_k + delta_k)
            sys_s.drive_temp_k += delta_k
            ship.add_alert(self.sim.tick, "WARNING", "thermal_spike", f"Drive/heatsink thermal spike (+{delta_k:.0f} K)")
            detail = f"Heatsink spiked to {sys_s.heatsink_temp_k:.1f} K"
        elif fault_kind == "reactor_degrade":
            if "b" in sys_s.banks:
                sys_s.banks["b"].status = "DEGRADED"
            ship.subsystems.node("reactor").apply_damage(0.35 * severity)
            ship.add_alert(self.sim.tick, "WARNING", "reactor_degrade", "Reactor Bank B degraded; manage bus loads")
            detail = "Reactor Bank B set to DEGRADED"
        elif fault_kind == "hull_breach":
            deck = str(data.get("deck_id") or "engineering")
            ship.compartments.apply_penetration(deck, breach_cm2=12.0 + 30.0 * severity, fire=(severity >= 0.6))
            ship.add_alert(self.sim.tick, "CRITICAL", "hull_breach", f"Compartment penetration on deck '{deck.upper()}'!")
            detail = f"Penetration breach injected in '{deck}' compartment"
        elif fault_kind == "coolant_leak":
            sys_s.set_radiator_deploy(False)
            sys_s.heatsink_temp_k = min(sys_s.heatsink_max_k, sys_s.heatsink_temp_k + 65.0)
            comp = ship.compartments.get("drive_room") or next(iter(ship.compartments.compartments.values()), None)
            if comp is not None:
                comp.coolant_leak = True
            ship.add_alert(self.sim.tick, "WARNING", "coolant_leak", "Coolant leak & radiator trip detected")
            detail = "Coolant leak active & radiators retracted"
        elif fault_kind == "hud_emp_blackout":
            sys_s.hud_bus_online = False
            ship.add_alert(self.sim.tick, "CRITICAL", "hud_trip", "HUD BUS TRIPPED; recover via ShipOS (~)")
            detail = "HUD bus tripped offline (ShipOS backup drill active)"
        elif fault_kind == "fuel_leak":
            loss_kg = round(sys_s.main_fuel_kg * (0.15 + 0.45 * severity), 2)
            sys_s.main_fuel_kg = max(0.0, sys_s.main_fuel_kg - loss_kg)
            ship.add_alert(self.sim.tick, "WARNING", "fuel_leak", f"Propellant feedline leak (-{loss_kg:.1f} kg)")
            detail = f"Drained {loss_kg:.1f} kg main propellant ({sys_s.main_fuel_kg:.1f} kg left)"
        else:  # clear_all_faults
            sys_s.hud_bus_online = True
            sys_s.set_radiator_deploy(True)
            sys_s.heatsink_temp_k = 300.0
            sys_s.drive_temp_k = 300.0
            for b in sys_s.banks.values():
                b.status = "NOMINAL"
            for n in ship.subsystems.nodes.values():
                n.restore()
            ship.compartments.repair_all()
            detail = "All ship subsystems, banks, HUD bus, and compartments restored"

        self._record_audit(
            principal_id=admin_principal_id,
            action=f"fault_{fault_kind}",
            target_id=sid,
            summary=f"Ship '{sid}': {detail}.",
        )
        return 200, {"ok": True, "target_type": "ship", "ship_id": sid, "fault_kind": fault_kind, "detail": detail}

    def npc_or_clock_order(self, data: dict[str, Any], *, admin_principal_id: str = "admin") -> tuple[int, dict[str, Any]]:
        order_kind = str(data.get("order_kind") or "retask_npc").strip().lower()
        if order_kind == "clock":
            act = str(data.get("clock_action") or "step").strip().lower()
            if act == "pause":
                self.paused = True
                self._record_audit(principal_id=admin_principal_id, action="clock_pause", target_id="sim", summary="Paused simulation.")
                return 200, {"ok": True, "paused": True, "tick": self.sim.tick}
            if act == "resume":
                self.paused = False
                self._record_audit(principal_id=admin_principal_id, action="clock_resume", target_id="sim", summary="Resumed simulation.")
                return 200, {"ok": True, "paused": False, "tick": self.sim.tick}
            if act == "step":
                ticks = max(1, min(1800, int(data.get("ticks", 60))))
                for _ in range(ticks):
                    if self.sim.finished:
                        break
                    self.sim.step()
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="clock_step",
                    target_id="sim",
                    summary=f"Advanced simulation by {ticks} ticks (-> T+{self.sim.tick * DT:.1f}s).",
                )
                return 200, {"ok": True, "tick": self.sim.tick, "sim_time_s": round(self.sim.tick * DT, 2)}
            if act == "load_scenario":
                if not self.allow_scenario_switch:
                    return 403, {"ok": False, "error": "scenario_switch_rehearsal_only"}
                scen_id = str(data.get("scenario_id") or "encounter_01").strip().lower()
                if not is_valid_scenario(scen_id):
                    return 404, {"ok": False, "error": f"unknown_scenario:{scen_id}"}
                new_sim = Simulation(scen_id, seed=42)
                self.sim = new_sim
                if self.on_sim_replaced is not None:
                    self.on_sim_replaced(new_sim)
                self._record_audit(
                    principal_id=admin_principal_id,
                    action="load_rehearsal_scenario",
                    target_id=scen_id,
                    summary=f"Loaded rehearsal scenario '{scen_id}'.",
                )
                return 200, {"ok": True, "scenario_id": scen_id, "tick": 0}
            return 400, {"ok": False, "error": f"unknown_clock_action:{act}"}

        eid = str(data.get("entity_id") or "").strip()
        contact = next((c for c in self.sim.contacts if c["id"] == eid), None)
        if contact is None:
            return 404, {"ok": False, "error": f"unknown_contact:{eid}"}
        task = str(data.get("task") or "hold_orbit").strip().lower()

        if task == "despawn":
            self.sim.contacts = [c for c in self.sim.contacts if c["id"] != eid]
            self._refresh_all()
            self._record_audit(principal_id=admin_principal_id, action="despawn_contact", target_id=eid, summary=f"Despawned contact '{eid}'.")
            return 200, {"ok": True, "entity_id": eid, "task": "despawned"}
        if task == "set_transponder":
            pub = bool(data.get("broadcast_transponder", bool(contact.get("anonymous_until_tracked", False))))
            contact["anonymous_until_tracked"] = not pub
            contact["emission"] = 1.4 if pub else 0.45
            self._refresh_all()
            self._record_audit(
                principal_id=admin_principal_id,
                action="toggle_transponder",
                target_id=eid,
                summary=f"Set contact '{eid}' transponder to {'PUBLIC' if pub else 'DARK'}.",
            )
            return 200, {"ok": True, "entity_id": eid, "broadcast_transponder": pub}
        if task == "intercept_ship":
            tgt_sid = str(data.get("target_ship_id") or self.sim.primary_ship_id).strip()
            tgt_s = self.sim.ships.get(tgt_sid) or self.sim.primary_ship
            spd = max(5.0, min(250.0, float(data.get("closing_mps", 35.0))))
            dir_to = normalize(sub(tgt_s.motion.position, tuple(contact["position_m"])), fallback=(1.0, 0.0, 0.0))
            contact["velocity_mps"] = list(add(tgt_s.motion.velocity, scale(dir_to, spd)))
            contact["hostile"] = bool(data.get("hostile", contact.get("hostile", True)))
            contact["ai_profile"] = "raider_expanse" if contact["hostile"] else "escort_friendly"
            self._refresh_all()
            self._record_audit(
                principal_id=admin_principal_id,
                action="retask_intercept",
                target_id=eid,
                summary=f"Ordered '{eid}' to intercept '{tgt_s.ship_id}' at +{spd:.0f} m/s.",
            )
            return 200, {"ok": True, "entity_id": eid, "velocity_mps": _r3(contact["velocity_mps"], 2)}

        contact["velocity_mps"] = [0.0, 0.0, 0.0]
        contact["ai_profile"] = None
        self._refresh_all()
        self._record_audit(principal_id=admin_principal_id, action="retask_hold", target_id=eid, summary=f"Ordered '{eid}' to hold position.")
        return 200, {"ok": True, "entity_id": eid, "order": "HOLD"}

    def manage_bookmark(self, data: dict[str, Any], *, admin_principal_id: str = "admin") -> tuple[int, dict[str, Any]]:
        action = str(data.get("action") or "create").strip().lower()
        if action == "list":
            return 200, {
                "ok": True,
                "bookmarks": [{k: v for k, v in bm.items() if k != "ckpt"} for bm in self.bookmarks.values()],
            }
        if action == "create":
            label = str(data.get("label") or "Sim Checkpoint").strip()[:64]
            bm_id = f"bm_{self.sim.tick}_{_safe_slug(label, 'snap')[:16]}_{uuid.uuid4().hex[:4]}"
            ckpt = self.sim.export_checkpoint(continuous=True)
            meta = {
                "bookmark_id": bm_id,
                "label": label,
                "created_utc": _utc_iso(),
                "sim_time_s": round(self.sim.tick * DT, 2),
                "tick": int(self.sim.tick),
                "principal_id": admin_principal_id,
                "size_bytes": len(json.dumps(ckpt, separators=(",", ":")).encode("utf-8")),
                "ckpt": ckpt,
            }
            self.bookmarks[bm_id] = meta
            if len(self.bookmarks) > MAX_DIRECTOR_BOOKMARKS:
                oldest_key = sorted(self.bookmarks.keys(), key=lambda k: self.bookmarks[k]["created_utc"])[0]
                self.bookmarks.pop(oldest_key, None)
            self._record_audit(
                principal_id=admin_principal_id,
                action="bookmark_create",
                target_id=bm_id,
                summary=f"Saved continuous mid-burn bookmark '{label}' ({bm_id}) at tick {self.sim.tick}.",
            )
            pub_meta = {k: v for k, v in meta.items() if k != "ckpt"}
            return 200, {"ok": True, "bookmark": pub_meta}
        if action == "delete":
            bm_id = str(data.get("bookmark_id") or "").strip()
            if bm_id not in self.bookmarks:
                return 404, {"ok": False, "error": f"unknown_bookmark:{bm_id}"}
            self.bookmarks.pop(bm_id, None)
            self._record_audit(principal_id=admin_principal_id, action="bookmark_delete", target_id=bm_id, summary=f"Deleted bookmark '{bm_id}'.")
            return 200, {"ok": True, "deleted": bm_id}
        if action == "restore":
            bm_id = str(data.get("bookmark_id") or "").strip()
            bm = self.bookmarks.get(bm_id)
            if bm is None:
                return 404, {"ok": False, "error": f"unknown_bookmark:{bm_id}"}
            restored = Simulation.from_checkpoint(
                copy.deepcopy(bm["ckpt"]),
                solo_mode=self.sim.primary_ship.pilot.solo_mode,
                join_token=self.sim.primary_ship.pilot.join_token,
                epoch=self.sim.epoch,
            )
            self.sim = restored
            if self.on_sim_replaced is not None:
                self.on_sim_replaced(restored)
            self._record_audit(
                principal_id=admin_principal_id,
                action="bookmark_restore",
                target_id=bm_id,
                summary=f"Rolled simulation back to bookmark '{bm['label']}' (tick {restored.tick}).",
            )
            return 200, {"ok": True, "restored_bookmark_id": bm_id, "tick": restored.tick}
        return 400, {"ok": False, "error": f"invalid_bookmark_action:{action}"}


def dispatch_director_api(
    method: str,
    path: str,
    data: dict[str, Any],
    *,
    director: PersistentLiveDirector | SimulationLiveDirector | None,
    is_admin: bool,
    admin_principal_id: str = "acc_admin",
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch `/api/v2/admin/director/*` requests with strict `403 admin_required` gating."""
    clean_path = path.split("?", 1)[0]
    if not clean_path.startswith("/api/v2/admin/director/"):
        return None
    if not is_admin:
        return 403, {"ok": False, "error": "admin_required"}
    if director is None:
        return 501, {"ok": False, "error": "live_director_not_attached"}

    if method == "GET" and clean_path == "/api/v2/admin/director/state":
        return 200, director.get_state()
    if method == "POST" and clean_path == "/api/v2/admin/director/spawn":
        return director.spawn_entity(data, admin_principal_id=admin_principal_id)
    if method == "POST" and clean_path == "/api/v2/admin/director/hail":
        return director.inject_hail_or_contract(data, admin_principal_id=admin_principal_id)
    if method == "POST" and clean_path == "/api/v2/admin/director/fault":
        return director.inject_fault(data, admin_principal_id=admin_principal_id)
    if method == "POST" and clean_path == "/api/v2/admin/director/npc-order":
        return director.npc_or_clock_order(data, admin_principal_id=admin_principal_id)
    if method == "POST" and clean_path == "/api/v2/admin/director/bookmark":
        return director.manage_bookmark(data, admin_principal_id=admin_principal_id)

    return 404, {"ok": False, "error": f"unknown_director_endpoint:{clean_path}"}


__all__ = [
    "MAX_DIRECTOR_BOOKMARKS",
    "PersistentLiveDirector",
    "SimulationLiveDirector",
    "VALID_SHIP_FAULTS",
    "VALID_SPAWN_KINDS",
    "VALID_STATION_FAULTS",
    "dispatch_director_api",
]
