"""Seed-deterministic Living Belt Sandbox procedural contract generator (Sprint 33 / ADR-037)."""
from __future__ import annotations

import random

from .narrative import FACTIONS

CONTRACT_ARCHETYPES = (
    "bounty_duel",
    "stealth_blockade",
    "gravity_salvage",
    "distress_rescue",
    "convoy_resupply",
)


def _encode_rng_state(state: tuple) -> list:
    ver, inner, gauss = state
    return [int(ver), [int(x) for x in inner], gauss]


def _decode_rng_state(data: list) -> tuple:
    ver, inner, gauss = data
    return (int(ver), tuple(int(x) for x in inner), gauss)


class LivingBeltSandbox:
    """Procedural endless contract board & dynamic Belt escalation."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = int(seed)
        self._rng = random.Random(self.seed)
        self.next_seq = 1
        self.escalation_level = 0
        self.completed_count = 0

    def _pick_targets(self, world) -> tuple[list[str], list[str], list[str]]:
        berths = [c["id"] for c in world.contacts if c.get("kind") == "berth"] or ["ceres_relay"]
        hostiles = [c["id"] for c in world.contacts if c.get("hostile") or "subsystems" in c]
        salvage = [
            c["id"]
            for c in world.contacts
            if c.get("kind") in ("ship", "salvage") and not c.get("hostile")
        ]
        return berths, hostiles, salvage

    def generate_contract(self, kind: str, world, *, index: int | None = None) -> dict:
        if kind not in CONTRACT_ARCHETYPES:
            raise ValueError(f"unknown_sandbox_archetype:{kind}")
        seq = self.next_seq if index is None else int(index)
        if index is None:
            self.next_seq += 1
        else:
            self.next_seq = max(self.next_seq, seq + 1)

        berths, hostiles, salvage = self._pick_targets(world)
        dest_berth = self._rng.choice(berths)
        faction = self._rng.choice(FACTIONS)
        hostile_id = self._rng.choice(hostiles) if hostiles else None
        target_id = self._rng.choice(salvage) if salvage else dest_berth

        rep_val = int(world.narrative.reputation.get(faction, 0)) if getattr(world, "narrative", None) else 0
        rep_bonus = max(-100, min(400, rep_val * 10))
        esc_bonus = self.escalation_level * 125
        jitter = self._rng.randint(25, 225)
        base_pay = {
            "bounty_duel": 750,
            "stealth_blockade": 620,
            "gravity_salvage": 680,
            "distress_rescue": 580,
            "convoy_resupply": 540,
        }[kind]
        bal = getattr(world, "balance", None)
        p_scale = float(bal.get("payout_scale", 1.0)) if isinstance(bal, dict) else 1.0
        reward = max(350, int(round((base_pay + rep_bonus + esc_bonus + jitter) * p_scale)))

        titles = {
            "bounty_duel": f"Bounty: {hostile_id or 'raider'}",
            "stealth_blockade": f"Blockade -> {dest_berth}",
            "gravity_salvage": f"Salvage {target_id} -> {dest_berth}",
            "distress_rescue": f"Rescue -> {dest_berth}",
            "convoy_resupply": f"Resupply -> {dest_berth}",
        }
        cid = f"lb_{seq:03d}_{kind}"
        contract = {
            "id": cid,
            "kind": kind,
            "faction": faction,
            "title": titles[kind],
            "dest_berth": dest_berth,
            "reward_credits": int(reward),
            "deadline_s": 3600.0,
            "status": "AVAILABLE",
            "accepted_tick": None,
        }
        if kind in ("bounty_duel", "distress_rescue") and hostile_id:
            contract["hostile_id"] = hostile_id
        if kind == "gravity_salvage":
            contract["target_id"] = target_id
        xfer_cnt = int(getattr(world, "transfer_completed_count", 0))
        if xfer_cnt > 0:
            contract["baseline_transfers"] = xfer_cnt
        return contract

    def populate_initial(self, world) -> None:
        order = list(CONTRACT_ARCHETYPES)
        self._rng.shuffle(order)
        contracts = world.primary_ship.sector.contracts
        for kind in order:
            c = self.generate_contract(kind, world)
            contracts[c["id"]] = c

    def on_contract_completed(self, world, ship, completed_id: str) -> dict:
        self.completed_count += 1
        self.escalation_level += 1
        done_c = ship.sector.contracts.get(completed_id) or {}
        faction = str(done_c.get("faction") or "")
        if faction and getattr(world, "narrative", None) is not None:
            world.narrative.reputation[faction] = int(world.narrative.reputation.get(faction, 0)) + 5

        kind = self._rng.choice(CONTRACT_ARCHETYPES)
        new_c = self.generate_contract(kind, world)
        ship.sector.contracts[new_c["id"]] = new_c
        ship.add_alert(
            world.tick,
            "INFO",
            "sandbox_contract_posted",
            f"Belt Board +{new_c['reward_credits']} cr: {new_c['title']} (ESC L{self.escalation_level})",
        )
        return new_c

    def snapshot_dict(self) -> dict:
        return {
            "sandbox_enabled": True,
            "sandbox_seed": self.seed,
            "sandbox_escalation": self.escalation_level,
            "sandbox_completed": self.completed_count,
        }

    def export_state(self) -> dict:
        return {
            "seed": self.seed,
            "next_seq": self.next_seq,
            "escalation_level": self.escalation_level,
            "completed_count": self.completed_count,
            "rng_state": _encode_rng_state(self._rng.getstate()),
        }

    def restore_state(self, data: dict) -> None:
        self.seed = int(data.get("seed", self.seed))
        self.next_seq = int(data.get("next_seq", self.next_seq))
        self.escalation_level = int(data.get("escalation_level", 0))
        self.completed_count = int(data.get("completed_count", 0))
        if isinstance(data.get("rng_state"), list):
            self._rng.setstate(_decode_rng_state(data["rng_state"]))
