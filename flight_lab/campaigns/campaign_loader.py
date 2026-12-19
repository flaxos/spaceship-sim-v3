"""Declarative multi-mission Campaign Loader & Branching Progression Resolver (CS-03 · ADR-098).

Bridges stock `iron_in_the_dust.py` (14 missions, Acts I–V) and custom Creation Suite overlay
campaigns (`content/campaigns/<campaign_id>.json`) with branching `next_mission_rules` and `endings`.
"""
from __future__ import annotations

import copy
from typing import Any

from ..creation.story_linter import campaign_condition_matches
from ..narrative import FACTIONS
from .iron_in_the_dust import CAMPAIGN_ID, CAMPAIGN_MISSIONS, CAMPAIGN_TITLE


def stock_iron_in_the_dust_manifest() -> dict[str, Any]:
    """Return the canonical declarative campaign manifest for stock 'Iron in the Dust'."""
    missions: list[dict[str, Any]] = []
    total = len(CAMPAIGN_MISSIONS)
    for idx, m in enumerate(CAMPAIGN_MISSIONS):
        nxt_sid = CAMPAIGN_MISSIONS[idx + 1]["scenario_id"] if idx + 1 < total else None
        missions.append({
            "node_id": str(m["scenario_id"]),
            "mission_num": int(m["mission_num"]),
            "act": int(m["act"]),
            "act_title": str(m["act_title"]),
            "scenario_id": str(m["scenario_id"]),
            "title": str(m["title"]),
            "default_hull": str(m["default_hull"]),
            "coop": bool(m["coop"]),
            "brief": str(m["brief"]),
            "next_mission_rules": [],
            "default_next_node_id": str(nxt_sid) if nxt_sid else None,
        })
    return {
        "campaign_id": CAMPAIGN_ID,
        "title": CAMPAIGN_TITLE,
        "subtitle": "14-Mission Hard-Sci-Fi Belt Story Campaign Across Acts I–V",
        "author": "Spaceship Sim V3",
        "starting_credits": 500,
        "initial_reputation": {f: 0 for f in FACTIONS},
        "initial_flags": {},
        "entry_node_id": "campaign_m01",
        "missions": missions,
        "endings": [
            {
                "ending_id": "FREE_BELT_ACCORD",
                "title": "Free Belt Accord",
                "summary": "Tycho Union and Ceres Combine forge an independent Belt defense charter.",
                "when": {"flag_set": {"pact_tycho_union": True}},
            },
            {
                "ending_id": "COALITION_ENFORCEMENT",
                "title": "Coalition Enforcement",
                "summary": "Coalition Naval taskforces establish direct treaty patrol across the Ring.",
                "when": {"flag_set": {"coalition_mandate": True}},
            },
            {
                "ending_id": "SYNDICATE_SHADOW",
                "title": "Syndicate Shadow",
                "summary": "Pallas Syndicate brokers control the quiet lanes behind closed transponders.",
                "when": {"flag_set": {"syndicate_bargain": True}},
            },
            {
                "ending_id": "PYRRHIC_SURVIVAL",
                "title": "Pyrrhic Survival",
                "summary": "Your crew survived Perihelion Fracture with scarred hulls and hard lessons.",
                "when": {},
            },
        ],
        "is_stock": True,
    }


def is_valid_campaign(campaign_id: str) -> bool:
    cid = str(campaign_id or "").strip().lower()
    if cid == CAMPAIGN_ID:
        return True
    from ..creation.registry import get_content_registry

    return get_content_registry().has_campaign(cid)


def list_all_campaigns() -> tuple[str, ...]:
    from ..creation.registry import get_content_registry

    return get_content_registry().list_campaign_ids()


def load_campaign(campaign_id: str = CAMPAIGN_ID) -> dict[str, Any]:
    """Load stock 'iron_in_the_dust' (precedence-protected) or a validated custom overlay campaign."""
    cid = str(campaign_id or CAMPAIGN_ID).strip().lower()
    if cid == CAMPAIGN_ID:
        return stock_iron_in_the_dust_manifest()
    from ..creation.registry import get_content_registry

    doc = get_content_registry().get_campaign(cid)
    if doc is None:
        raise KeyError(f"unknown_campaign:{cid}")
    return copy.deepcopy(doc)


def resolve_next_campaign_node(
    campaign_doc: dict[str, Any],
    current_node_or_scenario_id: str | None = None,
    *,
    flags: dict[str, Any] | None = None,
    reputation: dict[str, int] | None = None,
    black_boxes: dict[str, Any] | set[str] | None = None,
    last_outcome: str = "SUCCESS",
) -> dict[str, Any] | None:
    """Resolve the next mission node dict in `campaign_doc` (or `None` when the campaign concludes)."""
    missions = campaign_doc.get("missions") or ()
    if not missions:
        return None
    by_node = {str(m.get("node_id") or m.get("scenario_id")): m for m in missions}
    if not current_node_or_scenario_id:
        entry_id = str(campaign_doc.get("entry_node_id") or missions[0].get("node_id") or missions[0].get("scenario_id"))
        return copy.deepcopy(by_node.get(entry_id) or missions[0])

    cur_key = str(current_node_or_scenario_id).strip()
    cur_node = by_node.get(cur_key)
    if cur_node is None:
        cur_node = next((m for m in missions if str(m.get("scenario_id")) == cur_key), None)
    if cur_node is None:
        return None

    for rule in cur_node.get("next_mission_rules") or ():
        if not isinstance(rule, dict):
            continue
        if campaign_condition_matches(
            rule.get("when"),
            flags=flags,
            reputation=reputation,
            black_boxes=black_boxes,
            last_outcome=last_outcome,
        ):
            nxt_id = str(rule.get("next_node_id") or "").strip()
            if not nxt_id or nxt_id.upper() == "END":
                return None
            return copy.deepcopy(by_node.get(nxt_id))

    def_nxt = cur_node.get("default_next_node_id")
    if not def_nxt or str(def_nxt).strip().upper() == "END":
        return None
    return copy.deepcopy(by_node.get(str(def_nxt).strip()))


def resolve_campaign_ending(
    campaign_doc: dict[str, Any],
    *,
    flags: dict[str, Any] | None = None,
    reputation: dict[str, int] | None = None,
    black_boxes: dict[str, Any] | set[str] | None = None,
    last_outcome: str = "SUCCESS",
) -> str:
    """Evaluate authored campaign `endings` rules in order and return the matching `ending_id`."""
    for ending in campaign_doc.get("endings") or ():
        if not isinstance(ending, dict):
            continue
        if campaign_condition_matches(
            ending.get("when"),
            flags=flags,
            reputation=reputation,
            black_boxes=black_boxes,
            last_outcome=last_outcome,
        ):
            return str(ending.get("ending_id") or "CAMPAIGN_COMPLETE")
    return "PYRRHIC_SURVIVAL"


__all__ = [
    "is_valid_campaign",
    "list_all_campaigns",
    "load_campaign",
    "resolve_campaign_ending",
    "resolve_next_campaign_node",
    "stock_iron_in_the_dust_manifest",
]
