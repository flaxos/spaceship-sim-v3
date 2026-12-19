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
        self.current_node_id: str | None = None
        self.completed_missions: list[dict] = []
        self.reputation: dict[str, int] = {f: 0 for f in FACTIONS}
        self.credits: int = 500
        self.fleet: dict[str, dict] = {}
        self.black_boxes: dict[str, dict] = {}
        self.flags: dict[str, object] = {}
        if self.campaign_id != "iron_in_the_dust":
            try:
                from .campaigns.campaign_loader import load_campaign

                cdoc = load_campaign(self.campaign_id)
                self.credits = int(cdoc.get("starting_credits", 500))
                for f in FACTIONS:
                    self.reputation[f] = int((cdoc.get("initial_reputation") or {}).get(f, 0))
                self.flags = copy.deepcopy(dict(cdoc.get("initial_flags") or {}))
                self.current_node_id = str(cdoc.get("entry_node_id") or "") or None
            except Exception:
                pass

    def apply_simulation_result(self, sim, mission_id: str) -> None:
        snap = sim.snapshot()
        outcome = str(snap.get("outcome", "IN_PROGRESS"))
        prev_node = self.current_node_id or str(mission_id)
        self.completed_missions.append({
            "mission_id": str(mission_id),
            "node_id": prev_node,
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
        try:
            from .campaigns.campaign_loader import load_campaign, resolve_next_campaign_node

            cdoc = load_campaign(self.campaign_id)
            nxt = resolve_next_campaign_node(
                cdoc,
                prev_node,
                flags=self.flags,
                reputation=self.reputation,
                black_boxes=self.black_boxes,
                last_outcome=outcome,
            )
            self.current_node_id = str(nxt["node_id"]) if isinstance(nxt, dict) and nxt.get("node_id") else None
        except Exception:
            self.current_node_id = None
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

    def next_mission_node(self) -> dict | None:
        """Return the active/next mission node dict for this campaign (or `None` when completed)."""
        from .campaigns.campaign_loader import load_campaign, resolve_next_campaign_node

        cdoc = load_campaign(self.campaign_id)
        missions = cdoc.get("missions") or ()
        if not missions:
            return None
        by_node = {str(m.get("node_id") or m.get("scenario_id")): m for m in missions}
        if not self.completed_missions:
            entry_id = self.current_node_id or str(cdoc.get("entry_node_id") or missions[0].get("node_id"))
            return copy.deepcopy(by_node.get(entry_id) or missions[0])
        if self.current_node_id and self.current_node_id in by_node:
            return copy.deepcopy(by_node[self.current_node_id])
        if self.current_node_id is None and self.completed_missions:
            last = self.completed_missions[-1]
            return resolve_next_campaign_node(
                cdoc,
                str(last.get("node_id") or last.get("mission_id") or ""),
                flags=self.flags,
                reputation=self.reputation,
                black_boxes=self.black_boxes,
                last_outcome=str(last.get("outcome") or "SUCCESS"),
            )
        return None

    def next_mission_scenario_id(self) -> str | None:
        node = self.next_mission_node()
        return str(node["scenario_id"]) if isinstance(node, dict) and node.get("scenario_id") else None

    def determine_ending(self) -> str:
        """Compute narrative campaign ending from faction standings and story flags."""
        if self.campaign_id != "iron_in_the_dust":
            try:
                from .campaigns.campaign_loader import load_campaign, resolve_campaign_ending

                cdoc = load_campaign(self.campaign_id)
                last_out = str(self.completed_missions[-1].get("outcome", "SUCCESS")) if self.completed_missions else "SUCCESS"
                return resolve_campaign_ending(
                    cdoc,
                    flags=self.flags,
                    reputation=self.reputation,
                    black_boxes=self.black_boxes,
                    last_outcome=last_out,
                )
            except Exception:
                pass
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
            "current_node_id": self.current_node_id,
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
        if "current_node_id" in data:
            ledger.current_node_id = str(data["current_node_id"]) if data["current_node_id"] else None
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
