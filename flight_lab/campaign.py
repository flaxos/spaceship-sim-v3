"""Persistent multi-mission Campaign Ledger for 'Iron in the Dust' (Sprint 31 / ADR-035)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .narrative import FACTIONS


class CampaignLedger:
    """JSON-serializable multi-mission campaign progression across ships, reputation, black boxes & flags."""

    def __init__(self, campaign_id: str = "iron_in_the_dust") -> None:
        self.campaign_id: str = str(campaign_id)
        self.current_mission_index: int = 0
        self.completed_missions: list[dict] = []
        self.reputation: dict[str, int] = {f: 0 for f in FACTIONS}
        self.credits: int = 500
        self.fleet: dict[str, dict] = {}
        self.black_boxes: dict[str, dict] = {}
        self.flags: dict[str, object] = {}

    def apply_simulation_result(self, sim, mission_id: str) -> None:
        snap = sim.snapshot()
        outcome = str(snap.get("outcome", "IN_PROGRESS"))
        self.completed_missions.append({
            "mission_id": str(mission_id),
            "outcome": outcome,
            "ticks": int(sim.tick),
        })
        self.current_mission_index = len(self.completed_missions)
        # Reconcile faction reputation delta relative to zero or latest director standings.
        self.reputation = {f: int(sim.narrative.reputation.get(f, self.reputation.get(f, 0))) for f in FACTIONS}
        self.flags.update(copy.deepcopy(sim.narrative.flags))
        for bid, bdata in sim.narrative.recovered_black_boxes.items():
            self.black_boxes[bid] = copy.deepcopy(bdata)
        self.credits = max(self.credits, int(sim.primary_ship.sector.credits))
        for sid, ship in sim.ships.items():
            if ship.faction != "alpha":
                continue
            self.fleet[sid] = {
                "hull_id": ship.systems.hull_id,
                "loadout_id": ship.systems.loadout_id,
                "main_fuel_kg": float(ship.systems.main_fuel_kg),
                "rcs_fuel_kg": float(ship.systems.rcs_fuel_kg),
                "railgun_ammo": int(ship.systems.railgun_ammo),
                "torpedo_ammo": int(ship.systems.torpedo_ammo),
                "spare_parts": int(ship.systems.spare_parts),
                "subsystems": {k: {"health": float(n.health), "status": n.status} for k, n in ship.subsystems.nodes.items()},
            }

    def apply_to_simulation(self, sim) -> None:
        """Carry surviving player ship resources, credits, reputation, flags, and black boxes into next mission."""
        sim.narrative.reputation = {f: int(self.reputation.get(f, 0)) for f in FACTIONS}
        sim.narrative.flags.update(copy.deepcopy(self.flags))
        for bid, bdata in self.black_boxes.items():
            sim.narrative.recovered_black_boxes.setdefault(bid, copy.deepcopy(bdata))
        sim.primary_ship.sector.credits = int(self.credits)
        for sid, ship in sim.ships.items():
            if ship.faction != "alpha" or sid not in self.fleet:
                continue
            saved = self.fleet[sid]
            if saved.get("hull_id") != ship.systems.hull_id:
                continue
            if "main_fuel_kg" in saved and "initial_main_fuel_kg" not in sim.manifest.get("ship", {}):
                ship.systems.main_fuel_kg = min(ship.systems.main_fuel_cap_kg, max(12.0, float(saved["main_fuel_kg"])))
            if "rcs_fuel_kg" in saved:
                ship.systems.rcs_fuel_kg = min(ship.systems.rcs_fuel_cap_kg, max(6.0, float(saved["rcs_fuel_kg"])))
            if "railgun_ammo" in saved and ship.systems.railgun_ammo_cap > 0:
                ship.systems.railgun_ammo = min(ship.systems.railgun_ammo_cap, max(4, int(saved["railgun_ammo"])))
            if "torpedo_ammo" in saved and ship.systems.torpedo_ammo_cap > 0:
                ship.systems.torpedo_ammo = min(ship.systems.torpedo_ammo_cap, max(2, int(saved["torpedo_ammo"])))
            if "spare_parts" in saved:
                ship.systems.spare_parts = min(ship.systems.spare_parts_cap, max(1, int(saved["spare_parts"])))
            for sub_k, snode in (saved.get("subsystems") or {}).items():
                if sub_k in ship.subsystems.nodes:
                    # Minimum safe pre-sortie field readiness 0.65 so damaged campaigns are playable yet scarred.
                    h_val = max(0.65, min(1.0, float(snode.get("health", 1.0))))
                    ship.subsystems.nodes[sub_k].health = h_val
                    ship.subsystems.nodes[sub_k].status = "NOMINAL" if h_val >= 0.8 else "DEGRADED"

    def determine_ending(self) -> str:
        """Compute narrative campaign ending from faction standings and Acts I-IV story flags."""
        if self.flags.get("pact_tycho_union") or (
            self.reputation.get("tycho_union", 0) >= 20 and self.reputation.get("ceres_combine", 0) >= 10
        ):
            return "FREE_BELT_ACCORD"
        if self.flags.get("coalition_mandate") or self.reputation.get("coalition_navy", 0) >= 20:
            return "COALITION_ENFORCEMENT"
        if self.flags.get("syndicate_bargain") or self.reputation.get("pallas_syndicate", 0) >= 20:
            return "SYNDICATE_SHADOW"
        return "PYRRHIC_SURVIVAL"

    def to_dict(self) -> dict:
        return {
            "campaign_id": self.campaign_id,
            "current_mission_index": int(self.current_mission_index),
            "completed_missions": copy.deepcopy(self.completed_missions),
            "reputation": dict(self.reputation),
            "credits": int(self.credits),
            "fleet": copy.deepcopy(self.fleet),
            "black_boxes": copy.deepcopy(self.black_boxes),
            "flags": copy.deepcopy(self.flags),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CampaignLedger":
        ledger = cls(str(data.get("campaign_id", "iron_in_the_dust")))
        ledger.current_mission_index = int(data.get("current_mission_index", 0))
        ledger.completed_missions = copy.deepcopy(list(data.get("completed_missions") or ()))
        for f in FACTIONS:
            ledger.reputation[f] = int((data.get("reputation") or {}).get(f, 0))
        ledger.credits = int(data.get("credits", 500))
        ledger.fleet = copy.deepcopy(dict(data.get("fleet") or {}))
        ledger.black_boxes = copy.deepcopy(dict(data.get("black_boxes") or {}))
        ledger.flags = copy.deepcopy(dict(data.get("flags") or {}))
        return ledger

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: str | Path) -> "CampaignLedger":
        p = Path(path)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))
