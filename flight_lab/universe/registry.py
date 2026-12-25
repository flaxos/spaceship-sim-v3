"""Typed dynamic entity registry with stable IDs, permanent tombstones, and isolated PRNG streams."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import random
from typing import Any

from ..fleet import ShipActor
from ..hulls.schema import load_hull

VALID_ENTITY_KINDS = frozenset({
    "SHIP", "STATION", "WRECK", "PROJECTILE", "COUNTERMEASURE", "SALVAGE", "OTHER",
})
VALID_ENTITY_LIFECYCLES = frozenset({"ACTIVE", "DESTROYED", "RETIRED"})


def deterministic_entity_seed(universe_seed: int, entity_id: str) -> int:
    """Derive a stable per-entity 64-bit integer seed immune to registry insertion/deletion order."""
    digest = hashlib.sha256(f"{int(universe_seed)}:{entity_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def _export_rng_state(rng: random.Random) -> list:
    ver, internal, gauss_next = rng.getstate()
    return [int(ver), list(internal), gauss_next]


def _restore_rng_state(rng: random.Random, state: list) -> None:
    ver, internal, gauss_next = state
    rng.setstate((int(ver), tuple(int(x) for x in internal), gauss_next))


def _default_ship_manifest(ship_id: str, ship_cfg: dict) -> dict:
    hull = load_hull(str(ship_cfg.get("hull_id", "corvette_escort")))
    seats = list(hull.get("enabled_seats", ["helm", "engineering", "ops", "command"]))
    return {
        "scenario_id": "persistent_universe",
        "title": "Persistent Universe",
        "seed": 0,
        "enabled_seats": seats,
        "continuous_save": True,
        "unlimited_rcs": False,
        "contacts": [],
        "objective": {"type": "sector_sandbox"},
        "ship": dict(ship_cfg, id=ship_id, unlimited_rcs=False),
    }


@dataclass
class EntityRecord:
    """Authoritative record for one universe entity, its creation manifest, tombstone, and PRNG."""

    entity_id: str
    kind: str
    lifecycle: str
    created_ns: int
    faction: str = "neutral"
    owner_account_id: str | None = None
    destroyed_ns: int | None = None
    destroy_reason: str = ""
    revision: int = 0
    manifest: dict[str, Any] = field(default_factory=dict)
    frame_id: str = "SOL_ICRF"
    frame_revision: int = 0
    epoch_ns: int = 0
    fidelity: str = "ACTIVE"
    rng_seed: int = 0
    rng: random.Random = field(default_factory=random.Random, repr=False)
    actor: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.entity_id, str) or not self.entity_id.strip():
            raise ValueError("invalid_entity_id")
        self.kind = str(self.kind).upper()
        if self.kind not in VALID_ENTITY_KINDS:
            raise ValueError(f"invalid_entity_kind:{self.kind}")
        self.lifecycle = str(self.lifecycle).upper()
        if self.lifecycle not in VALID_ENTITY_LIFECYCLES:
            raise ValueError(f"invalid_entity_lifecycle:{self.lifecycle}")
        if self.destroyed_ns is not None and self.destroyed_ns < self.created_ns:
            raise ValueError("destroyed_before_created")

    def export_record(self, *, continuous: bool = True, copy_data: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "entity_id": self.entity_id,
            "kind": self.kind,
            "lifecycle": self.lifecycle,
            "faction": self.faction,
            "owner_account_id": self.owner_account_id,
            "created_ns": int(self.created_ns),
            "destroyed_ns": int(self.destroyed_ns) if self.destroyed_ns is not None else None,
            "destroy_reason": self.destroy_reason,
            "revision": int(self.revision),
            "manifest": deepcopy(self.manifest) if copy_data else self.manifest,
            "frame_id": self.frame_id,
            "frame_revision": int(self.frame_revision),
            "epoch_ns": int(self.epoch_ns),
            "fidelity": self.fidelity,
            "rng_seed": int(self.rng_seed),
            "rng_state": _export_rng_state(self.rng),
        }
        if self.kind == "SHIP" and isinstance(self.actor, ShipActor):
            astate = self.actor.export_state(continuous=continuous)
            # Never persist legacy unlimited_rcs training override or ephemeral manual arm
            astate["unlimited_rcs"] = False
            astate["subsystem_rng_seed"] = int(self.actor.subsystems.seed)
            out["actor_state"] = astate
        return out


class UniverseRegistry:
    """Typed registry owning all live entities and permanent tombstones in canonical ID order."""

    def __init__(self, universe_seed: int, *, epoch: str = "pu-epoch-0") -> None:
        self.universe_seed = int(universe_seed)
        self.epoch = str(epoch)
        self._records: dict[str, EntityRecord] = {}
        self._shared_sequences: dict[str, int] = {}
        self._shared_authenticated: set[str] = set()

    def __contains__(self, entity_id: str) -> bool:
        return entity_id in self._records

    def __len__(self) -> int:
        return len(self._records)

    def get(self, entity_id: str) -> EntityRecord | None:
        return self._records.get(entity_id)

    def ids(self, *, kind: str | None = None, lifecycle: str | None = None) -> list[str]:
        """Deterministic sorted entity ID list (immune to spawn/insertion order)."""
        out = []
        for eid in sorted(self._records.keys()):
            rec = self._records[eid]
            if kind is not None and rec.kind != kind:
                continue
            if lifecycle is not None and rec.lifecycle != lifecycle:
                continue
            out.append(eid)
        return out

    def records(self, *, kind: str | None = None, lifecycle: str | None = None) -> list[EntityRecord]:
        return [self._records[eid] for eid in self.ids(kind=kind, lifecycle=lifecycle)]

    def all_records(self) -> list[EntityRecord]:
        return self.records()

    def active_ships(self) -> list[EntityRecord]:
        return self.records(kind="SHIP", lifecycle="ACTIVE")

    def spawn_entity(
        self,
        entity_id: str,
        kind: str,
        *,
        created_ns: int,
        manifest: dict[str, Any] | None = None,
        faction: str = "neutral",
        owner_account_id: str | None = None,
        frame_id: str = "SOL_ICRF",
        fidelity: str = "ACTIVE",
    ) -> EntityRecord:
        if entity_id in self._records:
            raise ValueError(f"entity_id_already_exists:{entity_id}")
        eseed = deterministic_entity_seed(self.universe_seed, entity_id)
        rng = random.Random(eseed)
        rec = EntityRecord(
            entity_id=entity_id,
            kind=kind,
            lifecycle="ACTIVE",
            created_ns=int(created_ns),
            faction=str(faction),
            owner_account_id=owner_account_id,
            revision=0,
            manifest=deepcopy(manifest or {}),
            frame_id=str(frame_id),
            frame_revision=0,
            epoch_ns=int(created_ns),
            fidelity=str(fidelity),
            rng_seed=eseed,
            rng=rng,
        )
        self._records[entity_id] = rec
        return rec

    def spawn_ship(
        self,
        ship_id: str,
        hull_id: str,
        *,
        created_ns: int,
        position_m: list[float] | tuple[float, float, float] = (0.0, 0.0, 0.0),
        velocity_mps: list[float] | tuple[float, float, float] = (0.0, 0.0, 0.0),
        q: list[float] | tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0),
        loadout_id: str = "standard",
        drive_profile: str = "chemical_high_thrust",
        faction: str = "alpha",
        owner_account_id: str | None = None,
        frame_id: str = "SOL_ICRF",
        fidelity: str = "ACTIVE",
        extra_cfg: dict[str, Any] | None = None,
    ) -> EntityRecord:
        if ship_id in self._records:
            raise ValueError(f"entity_id_already_exists:{ship_id}")
        if extra_cfg and extra_cfg.get("unlimited_rcs"):
            raise ValueError("TRAINING_EXEMPTION_FORBIDDEN")
        ship_cfg: dict[str, Any] = {
            "id": ship_id,
            "hull_id": str(hull_id),
            "loadout": str(loadout_id),
            "drive_profile": str(drive_profile),
            "faction": str(faction),
            "physics_model": "expanse_v1",
            "position_m": [float(x) for x in position_m],
            "velocity_mps": [float(v) for v in velocity_mps],
            "q": [float(c) for c in q],
            "unlimited_rcs": False,
        }
        if extra_cfg:
            for k, v in extra_cfg.items():
                if k == "unlimited_rcs":
                    continue
                ship_cfg[k] = deepcopy(v)
        eseed = deterministic_entity_seed(self.universe_seed, ship_id)
        # Keep deterministic 31-bit seed for legacy ShipActor/SubsystemSet compatibility
        actor_seed = eseed & 0x7FFFFFFF
        manifest = _default_ship_manifest(ship_id, ship_cfg)
        actor = ShipActor(
            ship_cfg,
            manifest,
            epoch=self.epoch,
            seed=actor_seed,
            ceiling=1.0,
            solo_mode=False,
            join_token=None,
            hull_id_override=None,
            loadout_id_override=None,
            sector_save_path=None,
            shared_sequences=self._shared_sequences,
            shared_authenticated=self._shared_authenticated,
            index=0,  # Never index-dependent! Seed already uniquely derived from (universe_seed, ship_id).
        )
        actor.systems.unlimited_rcs = False
        rec = EntityRecord(
            entity_id=ship_id,
            kind="SHIP",
            lifecycle="ACTIVE",
            created_ns=int(created_ns),
            faction=str(faction),
            owner_account_id=owner_account_id,
            revision=0,
            manifest={"ship_cfg": deepcopy(ship_cfg)},
            frame_id=str(frame_id),
            frame_revision=0,
            epoch_ns=int(created_ns),
            fidelity=str(fidelity),
            rng_seed=eseed,
            rng=random.Random(eseed),
            actor=actor,
        )
        self._records[ship_id] = rec
        return rec

    def destroy_entity(
        self,
        entity_id: str,
        *,
        destroyed_ns: int,
        reason: str = "destroyed",
        spawn_wreck: bool = False,
    ) -> tuple[EntityRecord, EntityRecord | None]:
        """Permanently transition entity to DESTROYED tombstone; never permits ID reuse."""
        rec = self._records.get(entity_id)
        if rec is None:
            raise KeyError(f"unknown_entity:{entity_id}")
        if rec.lifecycle == "DESTROYED":
            return rec, None
        rec.lifecycle = "DESTROYED"
        rec.destroyed_ns = int(destroyed_ns)
        rec.destroy_reason = str(reason)
        rec.fidelity = "DESTROYED"
        rec.revision += 1
        if isinstance(rec.actor, ShipActor):
            rec.actor.pilot.latch(0, "entity_destroyed")
            rec.actor.assist.abort("entity_destroyed")
        wreck = None
        if spawn_wreck and rec.kind == "SHIP":
            wid = f"wreck_{entity_id}_{int(destroyed_ns)}"
            if wid not in self._records:
                w_manifest = {
                    "origin_entity_id": entity_id,
                    "hull_id": str(rec.actor.systems.hull_id) if isinstance(rec.actor, ShipActor) else "corvette_escort",
                    "reason": str(reason),
                    "primary_body_id": str(rec.frame_id.replace("BCI:", "")) if str(rec.frame_id).startswith("BCI:") else "ceres",
                    "position_m": list(rec.actor.motion.position) if isinstance(rec.actor, ShipActor) else [0.0, 0.0, 0.0],
                    "velocity_mps": list(rec.actor.motion.velocity) if isinstance(rec.actor, ShipActor) else [0.0, 0.0, 0.0],
                    "epoch_ns": int(destroyed_ns),
                    "salvage_alloy_kg": round(max(25.0, min(800.0, float(rec.actor.systems.dry_mass_kg) * 0.12)), 2) if isinstance(rec.actor, ShipActor) else 120.0,
                    "salvaged_alloy_kg": 0.0,
                }
                wreck = self.spawn_entity(
                    wid,
                    "WRECK",
                    created_ns=int(destroyed_ns),
                    manifest=w_manifest,
                    faction=rec.faction,
                    owner_account_id=rec.owner_account_id,
                    frame_id=rec.frame_id,
                    fidelity="DESTROYED",
                )
        return rec, wreck

    def export_state(self, *, continuous: bool = True, copy_data: bool = True) -> dict[str, Any]:
        return {
            "universe_seed": int(self.universe_seed),
            "entities": [
                self._records[eid].export_record(continuous=continuous, copy_data=copy_data)
                for eid in sorted(self._records.keys())
            ],
        }

    @classmethod
    def from_state(cls, data: dict[str, Any], *, epoch: str) -> "UniverseRegistry":
        reg = cls(int(data["universe_seed"]), epoch=epoch)
        for item in data.get("entities", ()):
            eid = str(item["entity_id"])
            kind = str(item["kind"]).upper()
            lifecycle = str(item["lifecycle"]).upper()
            created_ns = int(item["created_ns"])
            manifest = deepcopy(item.get("manifest") or {})
            if kind == "SHIP":
                ship_cfg = deepcopy(manifest.get("ship_cfg") or {})
                rec = reg.spawn_ship(
                    eid,
                    str(ship_cfg.get("hull_id", "corvette_escort")),
                    created_ns=created_ns,
                    position_m=ship_cfg.get("position_m", [0.0, 0.0, 0.0]),
                    velocity_mps=ship_cfg.get("velocity_mps", [0.0, 0.0, 0.0]),
                    q=ship_cfg.get("q", [1.0, 0.0, 0.0, 0.0]),
                    loadout_id=str(ship_cfg.get("loadout", "standard")),
                    drive_profile=str(ship_cfg.get("drive_profile", "chemical_high_thrust")),
                    faction=str(item.get("faction", "alpha")),
                    owner_account_id=item.get("owner_account_id"),
                    frame_id=str(item.get("frame_id", "SOL_ICRF")),
                    fidelity=str(item.get("fidelity", "ACTIVE")),
                    extra_cfg={k: v for k, v in ship_cfg.items() if k not in ("id", "hull_id", "loadout", "drive_profile", "faction", "position_m", "velocity_mps", "q", "unlimited_rcs")},
                )
                astate = item.get("actor_state")
                if isinstance(astate, dict) and isinstance(rec.actor, ShipActor):
                    # Restore actor state WITHOUT restoring legacy session arming or unapproved assist!
                    safe_astate = deepcopy(astate)
                    safe_astate["unlimited_rcs"] = False
                    safe_astate.pop("assist", None)
                    safe_astate.pop("pilot", None)
                    rec.actor.restore_state(safe_astate, [], resume_armed=False)
                    # Explicitly preserve exact per-entity subsystem seed (closes PU-00 Probe 3!)
                    sub_seed = int(astate.get("subsystem_rng_seed", rec.rng_seed & 0x7FFFFFFF))
                    rec.actor.subsystems.seed = sub_seed
                    rec.actor.systems.unlimited_rcs = False
                    rec.actor.assist.abort("restored_unapproved_cleared")
            else:
                rec = reg.spawn_entity(
                    eid,
                    kind,
                    created_ns=created_ns,
                    manifest=manifest,
                    faction=str(item.get("faction", "neutral")),
                    owner_account_id=item.get("owner_account_id"),
                    frame_id=str(item.get("frame_id", "SOL_ICRF")),
                    fidelity=str(item.get("fidelity", "ACTIVE")),
                )
            rec.lifecycle = lifecycle
            rec.destroyed_ns = int(item["destroyed_ns"]) if item.get("destroyed_ns") is not None else None
            rec.destroy_reason = str(item.get("destroy_reason", ""))
            rec.revision = int(item.get("revision", 0))
            rec.frame_revision = int(item.get("frame_revision", 0))
            rec.epoch_ns = int(item.get("epoch_ns", created_ns))
            rec.rng_seed = int(item.get("rng_seed", rec.rng_seed))
            if isinstance(item.get("rng_state"), list):
                _restore_rng_state(rec.rng, item["rng_state"])
        return reg
