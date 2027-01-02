"""Persistent Universe Faction Story Arcs & Multi-Chapter Career Contracts (PU-45, ADR-133)."""
from __future__ import annotations

from typing import Any, Callable

STORY_ARCS_CONFIG_KEY = "_pu_story_arcs_state"


UNLOCK_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "unlock_tycho_refit_discount": {
        "id": "unlock_tycho_refit_discount",
        "title": "Wick Yard Shipwright Voucher",
        "effect": "+10% Drydock Refit Discount",
    },
    "unlock_shadow_manifest": {
        "id": "unlock_shadow_manifest",
        "title": "Shadow Manifest",
        "effect": "-10 Customs Heat Accumulation",
    },
    "unlock_jovian_priority_berth": {
        "id": "unlock_jovian_priority_berth",
        "title": "Jovian Priority Berth",
        "effect": "Waives Watchlist Port Tariff",
    },
}


STORY_ARC_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "arc_id": "arc_ceres_water_compact",
        "title": "Ceres Water Compact",
        "faction_id": "ceres_combine",
        "faction_name": "Ceres Combine",
        "summary": "Help Ceres Combine stabilize orbital ice reserves, complete local haulage, and ratify the Free Port Water Compact.",
        "chapters": [
            {
                "chapter_id": "ch1_berth_check",
                "title": "1. Ceres Low Dock Inspection",
                "objective_hint": "Dock any player ship at Ceres Low Depot for Guild manifest sign-off.",
                "objective_kind": "dock_station",
                "target_station_id": "ceres_low_depot",
                "choices": [
                    {
                        "choice_id": "priority_dispatch",
                        "label": "Priority Dispatch (+600 Cr, +4 Standing)",
                        "reward_cr": 600.0,
                        "standing_pts": 4,
                    },
                    {
                        "choice_id": "guild_patronage",
                        "label": "Guild Patronage (+300 Cr, +10 Standing)",
                        "reward_cr": 300.0,
                        "standing_pts": 10,
                    },
                ],
            },
            {
                "chapter_id": "ch2_high_depot",
                "title": "2. Ceres High Supply Run",
                "objective_hint": "Dock at Ceres High Depot or complete 1 freight contract / asteroid extraction.",
                "objective_kind": "high_depot_or_haul",
                "target_station_id": "ceres_high_depot",
                "choices": [
                    {
                        "choice_id": "fast_settlement",
                        "label": "Fast Credit Settlement (+1,200 Cr, +4 Standing)",
                        "reward_cr": 1200.0,
                        "standing_pts": 4,
                    },
                    {
                        "choice_id": "belt_standing",
                        "label": "Reinvest in Guild Standing (+600 Cr, +12 Standing)",
                        "reward_cr": 600.0,
                        "standing_pts": 12,
                    },
                ],
            },
            {
                "chapter_id": "ch3_ratification",
                "title": "3. Compact Ratification",
                "objective_hint": "Hold or move >= 100 kg of cargo/hangar stock, or earn >= 500 Cr total career profit while docked at Ceres.",
                "objective_kind": "ceres_reserve_or_profit",
                "choices": [
                    {
                        "choice_id": "free_port",
                        "label": "Sign Free Port Charter (+1,800 Cr, +8 Standing)",
                        "reward_cr": 1800.0,
                        "standing_pts": 8,
                    },
                    {
                        "choice_id": "syndicate_bond",
                        "label": "Issue Guild Bond (+1,000 Cr, +16 Standing)",
                        "reward_cr": 1000.0,
                        "standing_pts": 16,
                    },
                ],
            },
        ],
    },
    {
        "arc_id": "arc_inner_rim_relay",
        "title": "Inner Rim Signal Relay",
        "faction_id": "coalition_navy",
        "faction_name": "Coalition Navy",
        "summary": "Verify ship combat readiness, transmit an orbital dispatch hail, and earn Coalition Navy escort clearance.",
        "chapters": [
            {
                "chapter_id": "ch1_torch_ready",
                "title": "1. Torch Readiness Check",
                "objective_hint": "Ensure hull integrity >= 90% and main propellant >= 150 kg.",
                "objective_kind": "ship_readiness",
                "min_fuel_kg": 150.0,
                "min_hull": 0.90,
                "choices": [
                    {
                        "choice_id": "courier_retainer",
                        "label": "Accept Courier Retainer (+900 Cr, +4 Standing)",
                        "reward_cr": 900.0,
                        "standing_pts": 4,
                    },
                    {
                        "choice_id": "navy_commission",
                        "label": "Accept Naval Commission (+500 Cr, +10 Standing)",
                        "reward_cr": 500.0,
                        "standing_pts": 10,
                    },
                ],
            },
            {
                "chapter_id": "ch2_comms_dispatch",
                "title": "2. Orbital Relay Broadcast",
                "objective_hint": "Queue or transmit a radio hail via Comms Relay, or undock into orbit.",
                "objective_kind": "comms_or_undock",
                "choices": [
                    {
                        "choice_id": "open_frequency",
                        "label": "Broadcast Open Advisory (+1,100 Cr, +8 Standing)",
                        "reward_cr": 1100.0,
                        "standing_pts": 8,
                    },
                    {
                        "choice_id": "coded_burst",
                        "label": "Encrypted Navy Burst (+700 Cr, +14 Standing)",
                        "reward_cr": 700.0,
                        "standing_pts": 14,
                    },
                ],
            },
            {
                "chapter_id": "ch3_escort_clearance",
                "title": "3. Coalition Escort Clearance",
                "objective_hint": "Reach Coalition Navy standing >= 5 or complete any freight contract / sector event.",
                "objective_kind": "navy_standing_or_contract",
                "choices": [
                    {
                        "choice_id": "commendation",
                        "label": "Escort Commendation (+2,000 Cr, +12 Standing)",
                        "reward_cr": 2000.0,
                        "standing_pts": 12,
                    },
                    {
                        "choice_id": "patronage_grant",
                        "label": "Naval Drydock Voucher (+1,200 Cr, +20 Standing)",
                        "reward_cr": 1200.0,
                        "standing_pts": 20,
                    },
                ],
            },
        ],
    },
    {
        "arc_id": "arc_outer_ice_run",
        "title": "Outer System Ice Run",
        "faction_id": "outer_rim_alliance",
        "faction_name": "Outer Rim Alliance",
        "summary": "Fit an interplanetary torch drive, prospect Belt deposits or log trade receipts, and prepare for outer-system hauling.",
        "chapters": [
            {
                "chapter_id": "ch1_torch_fit",
                "title": "1. High-Isp Torch Inspection",
                "objective_hint": "Equip Fusion or Longburn drive with >= 250 kg main propellant.",
                "objective_kind": "high_isp_torch",
                "min_fuel_kg": 250.0,
                "choices": [
                    {
                        "choice_id": "ice_hauler",
                        "label": "Sign Outer Ice Charter (+1,000 Cr, +5 Standing)",
                        "reward_cr": 1000.0,
                        "standing_pts": 5,
                    },
                    {
                        "choice_id": "rim_pioneer",
                        "label": "Claim Rim Pioneer Tag (+600 Cr, +12 Standing)",
                        "reward_cr": 600.0,
                        "standing_pts": 12,
                    },
                ],
            },
            {
                "chapter_id": "ch2_prospect_or_trade",
                "title": "2. Belt Survey or Trade Custody",
                "objective_hint": "Survey at least 1 asteroid deposit or log at least 1 station trade/contract receipt.",
                "objective_kind": "survey_or_receipt",
                "choices": [
                    {
                        "choice_id": "claim_stakes",
                        "label": "File Mining Stake (+1,400 Cr, +10 Standing)",
                        "reward_cr": 1400.0,
                        "standing_pts": 10,
                    },
                    {
                        "choice_id": "refined_quota",
                        "label": "Pledge Outer Water Quota (+900 Cr, +16 Standing)",
                        "reward_cr": 900.0,
                        "standing_pts": 16,
                    },
                ],
            },
            {
                "chapter_id": "ch3_rim_horizon",
                "title": "3. Saturn & Frontier Horizon",
                "objective_hint": "Equip Longburn drive (>= 500 kg capacity) or dock outside Ceres.",
                "objective_kind": "frontier_capable",
                "choices": [
                    {
                        "choice_id": "rim_captain",
                        "label": "Outer Rim Captain Payout (+2,500 Cr, +15 Standing)",
                        "reward_cr": 2500.0,
                        "standing_pts": 15,
                    },
                    {
                        "choice_id": "alliance_seat",
                        "label": "Alliance Shipyard Seat (+1,500 Cr, +25 Standing)",
                        "reward_cr": 1500.0,
                        "standing_pts": 25,
                    },
                ],
            },
        ],
    },
    {
        "arc_id": "arc_tycho_shipwright_guild",
        "title": "Wick Yard Shipwright Guild",
        "faction_id": "tycho_union",
        "faction_name": "Belt Yard Union",
        "summary": "Earn master-wright credentials with Belt Yard Union to secure permanent drydock refit discounts across the Belt.",
        "completion_unlock": "unlock_tycho_refit_discount",
        "completion_unlock_label": "Wick Yard Shipwright Voucher (+10% Drydock Refit Discount)",
        "chapters": [
            {
                "chapter_id": "ch1_yard_checkin",
                "title": "1. Yard Berthing Audit",
                "objective_hint": "Dock at Ceres Low Depot for Wick Yard structural inspection.",
                "objective_kind": "dock_station",
                "target_station_id": "ceres_low_depot",
                "choices": [
                    {
                        "choice_id": "union_inspector",
                        "label": "Union Inspector Sign-Off (+500 Cr, +6 Belt Yard Union)",
                        "reward_cr": 500.0,
                        "standing_pts": 6,
                    },
                    {
                        "choice_id": "combine_expedite",
                        "label": "Expedite via Combine (+800 Cr, +3 Belt Yard, +2 Combine)",
                        "reward_cr": 800.0,
                        "standing_pts": 3,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 2,
                    },
                ],
            },
            {
                "chapter_id": "ch2_hull_readiness",
                "title": "2. Pressure Hull & Fuel Proof",
                "objective_hint": "Maintain hull integrity >= 90% and main propellant >= 150 kg.",
                "objective_kind": "ship_readiness",
                "min_fuel_kg": 150.0,
                "min_hull": 0.90,
                "choices": [
                    {
                        "choice_id": "strict_log",
                        "label": "File Union Weld Log (+700 Cr, +8 Belt Yard Union)",
                        "reward_cr": 700.0,
                        "standing_pts": 8,
                    },
                    {
                        "choice_id": "navy_spec",
                        "label": "Dual-Certify Navy Spec (+900 Cr, +4 Belt Yard, -1 Combine)",
                        "reward_cr": 900.0,
                        "standing_pts": 4,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": -1,
                    },
                ],
            },
            {
                "chapter_id": "ch3_materials_trace",
                "title": "3. Alloy Supply Trace",
                "objective_hint": "Survey 1 asteroid deposit or record a trade/cargo custody receipt.",
                "objective_kind": "survey_or_receipt",
                "choices": [
                    {
                        "choice_id": "open_assay",
                        "label": "Publish Open Assay (+1,000 Cr, +8 Belt Yard Union)",
                        "reward_cr": 1000.0,
                        "standing_pts": 8,
                    },
                    {
                        "choice_id": "exclusive_bid",
                        "label": "Reserve for Wick Yard Docks (+1,300 Cr, +12 Belt Yard Union)",
                        "reward_cr": 1300.0,
                        "standing_pts": 12,
                    },
                ],
            },
            {
                "chapter_id": "ch4_guild_voucher",
                "title": "4. Master Shipwright Seal",
                "objective_hint": "Dock at Ceres with >= 500 Cr or hold >= 100 kg cargo to seal the guild charter.",
                "objective_kind": "ceres_reserve_or_profit",
                "choices": [
                    {
                        "choice_id": "guild_voucher",
                        "label": "Claim Guild Voucher (+1,200 Cr, +12 Belt Yard, +10% Refit)",
                        "reward_cr": 1200.0,
                        "standing_pts": 12,
                    },
                    {
                        "choice_id": "open_yard_stipend",
                        "label": "Take Yard Stipend (+1,800 Cr, +6 Belt Yard, +10% Refit)",
                        "reward_cr": 1800.0,
                        "standing_pts": 6,
                    },
                ],
            },
        ],
    },
    {
        "arc_id": "arc_pallas_shadow_lanes",
        "title": "Pallas Shadow Lanes",
        "faction_id": "pallas_syndicate",
        "faction_name": "Pallas Syndicate",
        "summary": "Run quiet corridors for Pallas Syndicate, balancing faction standing and customs heat to unlock a forged Shadow Manifest.",
        "completion_unlock": "unlock_shadow_manifest",
        "completion_unlock_label": "Shadow Manifest (-10 Customs Heat Accumulation)",
        "chapters": [
            {
                "chapter_id": "ch1_dark_contact",
                "title": "1. Off-Grid Beacon Check",
                "objective_hint": "Transmit a Comms hail or undock into orbit to clear station sensors.",
                "objective_kind": "comms_or_undock",
                "choices": [
                    {
                        "choice_id": "quiet_burst",
                        "label": "Tight-Beam Drop (+700 Cr, +5 Coalition Heat)",
                        "reward_cr": 700.0,
                        "standing_pts": 0,
                        "heat_delta": 5,
                        "heat_faction_id": "coalition_navy",
                    },
                    {
                        "choice_id": "bribe_relay",
                        "label": "Cover Fee Relay (+400 Cr, +2 Combine Standing)",
                        "reward_cr": 400.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 2,
                    },
                ],
            },
            {
                "chapter_id": "ch2_cold_drift",
                "title": "2. Running Cold Drill",
                "objective_hint": "Cut main drive, retract radiators, and cool down so thermal signature reads COLD.",
                "objective_kind": "running_cold_check",
                "choices": [
                    {
                        "choice_id": "ghost_pass",
                        "label": "Log Ghost Pass (+1,100 Cr, -2 Navy Standing, +10 Navy Heat)",
                        "reward_cr": 1100.0,
                        "standing_pts": 0,
                        "rival_faction_id": "coalition_navy",
                        "rival_standing_delta": -2,
                        "heat_delta": 10,
                        "heat_faction_id": "coalition_navy",
                    },
                    {
                        "choice_id": "clean_cover",
                        "label": "File Cover Transit (+600 Cr, +2 Combine Standing)",
                        "reward_cr": 600.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 2,
                    },
                ],
            },
            {
                "chapter_id": "ch3_dead_drop",
                "title": "3. Belt Dead-Drop Manifest",
                "objective_hint": "Survey 1 asteroid deposit or record a trade/cargo custody receipt.",
                "objective_kind": "survey_or_receipt",
                "choices": [
                    {
                        "choice_id": "skim_manifest",
                        "label": "Skim Manifest (+1,500 Cr, +10 Combine Heat)",
                        "reward_cr": 1500.0,
                        "standing_pts": 0,
                        "heat_delta": 10,
                        "heat_faction_id": "ceres_combine",
                    },
                    {
                        "choice_id": "share_nav_data",
                        "label": "Tip Union Salvors (+900 Cr, +4 Belt Yard Union)",
                        "reward_cr": 900.0,
                        "standing_pts": 0,
                        "rival_faction_id": "tycho_union",
                        "rival_standing_delta": 4,
                    },
                ],
            },
            {
                "chapter_id": "ch4_shadow_seal",
                "title": "4. Forged Clearance Seal",
                "objective_hint": "Dock at Ceres High Depot or complete 1 freight contract / asteroid extraction.",
                "objective_kind": "high_depot_or_haul",
                "target_station_id": "ceres_high_depot",
                "choices": [
                    {
                        "choice_id": "keep_shadow_codes",
                        "label": "Keep Shadow Manifest (+1,400 Cr, -10 Customs Heat Unlock)",
                        "reward_cr": 1400.0,
                        "standing_pts": 0,
                    },
                    {
                        "choice_id": "double_agent",
                        "label": "Share Copy w/ Navy (+800 Cr, +5 Navy, -10 Heat Unlock)",
                        "reward_cr": 800.0,
                        "standing_pts": 0,
                        "rival_faction_id": "coalition_navy",
                        "rival_standing_delta": 5,
                    },
                ],
            },
        ],
    },
    {
        "arc_id": "arc_ganymede_breadbasket",
        "title": "Ganymede Breadbasket Run",
        "faction_id": "ganymede_coop",
        "faction_name": "Ganymede Cooperative",
        "summary": "Build reliable Belt-to-Jovian food and ice lanes to earn priority berth clearance waiving watchlist tariffs.",
        "completion_unlock": "unlock_jovian_priority_berth",
        "completion_unlock_label": "Jovian Priority Berth (Waives Watchlist Port Tariff)",
        "chapters": [
            {
                "chapter_id": "ch1_hydro_manifest",
                "title": "1. Hydroponics Load Check",
                "objective_hint": "Dock at Ceres Low Depot to register cold-chain food haulage.",
                "objective_kind": "dock_station",
                "target_station_id": "ceres_low_depot",
                "choices": [
                    {
                        "choice_id": "coop_charter",
                        "label": "Sign Coop Charter (+600 Cr, +5 Ceres Combine)",
                        "reward_cr": 600.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 5,
                    },
                    {
                        "choice_id": "fast_haul_fee",
                        "label": "Fast Haul Retainer (+900 Cr, +2 Belt Yard Union)",
                        "reward_cr": 900.0,
                        "standing_pts": 0,
                        "rival_faction_id": "tycho_union",
                        "rival_standing_delta": 2,
                    },
                ],
            },
            {
                "chapter_id": "ch2_high_orb_transfer",
                "title": "2. Orbital Cold-Chain Hop",
                "objective_hint": "Dock at Ceres High Depot or complete 1 freight contract / asteroid extraction.",
                "objective_kind": "high_depot_or_haul",
                "target_station_id": "ceres_high_depot",
                "choices": [
                    {
                        "choice_id": "priority_ration",
                        "label": "Reserve Ration Bay (+1,100 Cr, +6 Belt Yard Union)",
                        "reward_cr": 1100.0,
                        "standing_pts": 0,
                        "rival_faction_id": "tycho_union",
                        "rival_standing_delta": 6,
                    },
                    {
                        "choice_id": "open_market_bonus",
                        "label": "Market Spread Bonus (+1,500 Cr, +3 Combine)",
                        "reward_cr": 1500.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 3,
                    },
                ],
            },
            {
                "chapter_id": "ch3_torch_proof",
                "title": "3. Long-Haul Torch Proof",
                "objective_hint": "Equip Fusion or Longburn drive with >= 250 kg main propellant.",
                "objective_kind": "high_isp_torch",
                "min_fuel_kg": 250.0,
                "choices": [
                    {
                        "choice_id": "coop_escort_tag",
                        "label": "Jovian Escort Tag (+1,300 Cr, +5 Coalition Navy)",
                        "reward_cr": 1300.0,
                        "standing_pts": 0,
                        "rival_faction_id": "coalition_navy",
                        "rival_standing_delta": 5,
                    },
                    {
                        "choice_id": "bulk_freight_bond",
                        "label": "Bulk Freight Bond (+1,700 Cr, +4 Combine)",
                        "reward_cr": 1700.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 4,
                    },
                ],
            },
            {
                "chapter_id": "ch4_priority_berth",
                "title": "4. Jovian Priority Berth Pass",
                "objective_hint": "Equip Longburn drive (>= 500 kg fuel cap) or travel beyond Ceres.",
                "objective_kind": "frontier_capable",
                "choices": [
                    {
                        "choice_id": "seal_priority_pass",
                        "label": "Seal Priority Berth (+2,000 Cr, Tariff Waiver Unlock)",
                        "reward_cr": 2000.0,
                        "standing_pts": 0,
                    },
                    {
                        "choice_id": "grain_trust_chair",
                        "label": "Join Grain Trust (+1,400 Cr, +8 Combine, Tariff Waiver)",
                        "reward_cr": 1400.0,
                        "standing_pts": 0,
                        "rival_faction_id": "ceres_combine",
                        "rival_standing_delta": 8,
                    },
                ],
            },
        ],
    },
)


def _arc_def_map() -> dict[str, dict[str, Any]]:
    return {str(a["arc_id"]): a for a in STORY_ARC_DEFINITIONS}


class StoryArcDirector:
    """Account-scoped PU narrative progression with genuine ship-state objectives & zero-sum payouts."""

    def __init__(self, world: Any, on_mutated: Callable[[], None] | None = None) -> None:
        self.world = world
        self.on_mutated = on_mutated
        # progress[(account_id, arc_id)] -> {status, chapter_index, selected_choice_id, completed_chapters, choices_history}
        self._progress: dict[tuple[str, str], dict[str, Any]] = {}
        # unlocks[account_id] -> sorted list of granted career unlock IDs (F-04)
        self._unlocks: dict[str, list[str]] = {}
        # Latest agreed dispatch per account and desk. Operative terms are scoped to the ship and source.
        self._civilian_contacts: dict[str, dict[str, dict[str, Any]]] = {}
        self.revision: int = 0

    def civilian_contact(self, account: str, kind: str, ship: str, station: str, now_ns: int,
                         *, include_used: bool = False) -> dict[str, Any]:
        row = self._civilian_contacts.get(account, {}).get(kind)
        if (row and row["ship_id"] == ship and row["station_id"] == station
                and now_ns < row["until_ns"] and (include_used or not row["used_id"])):
            if kind == "relief" and row["target_id"] not in self.world.crises.active_crises:
                return {}
            return row
        return {}

    def file_civilian_contact(self, account: str, kind: str, *, source_id: str, ship: str,
                              station: str, target_id: str, until_ns: int, note: str) -> None:
        contacts = self._civilian_contacts.setdefault(account, {})
        if contacts.get(kind, {}).get("source_id") == source_id:
            return
        contacts[kind] = {"source_id": source_id, "ship_id": ship, "station_id": station,
                          "target_id": target_id, "until_ns": until_ns, "note": note, "used_id": ""}
        # Called inside the normal Comms mutation. Save the receipt and its effect together.
        self.revision += 1

    def use_civilian_contact(self, row: dict[str, Any], used_id: str) -> None:
        row["used_id"] = used_id
        self.revision += 1

    def civilian_contact_notes(self, account: str, ship: str) -> list[str]:
        now_ns = self.world.runtime.clock.sim_time_ns
        return [row["note"] for kind, row in sorted(self._civilian_contacts.get(account, {}).items())
                if row["ship_id"] == ship and self.civilian_contact(account, kind, ship, row["station_id"], now_ns)]


    def account_unlocks(self, account_id: str) -> list[str]:
        aid = str(account_id or "").strip()
        return sorted(set(self._unlocks.get(aid, [])))

    def export_state(self) -> dict[str, Any]:
        rows = []
        for (acct, arc_id), st in sorted(self._progress.items()):
            rows.append({
                "account_id": acct,
                "arc_id": arc_id,
                "status": str(st.get("status", "LOCKED")),
                "chapter_index": int(st.get("chapter_index", 0)),
                "selected_choice_id": str(st.get("selected_choice_id", "")),
                "completed_chapters": list(st.get("completed_chapters", [])),
                "choices_history": dict(st.get("choices_history", {})),
            })
        unlocks_out = {str(k): sorted(set(v)) for k, v in sorted(self._unlocks.items()) if v}
        return {"revision": int(self.revision), "progress": rows, "unlocks": unlocks_out,
                "civilian_contacts": self._civilian_contacts}

    def restore_state(self, saved: dict[str, Any]) -> None:
        self._civilian_contacts = saved.get("civilian_contacts", {})
        self._progress.clear()
        self._unlocks.clear()
        self.revision = int(saved.get("revision", 0))
        for item in saved.get("progress") or []:
            if not isinstance(item, dict):
                continue
            acct = str(item.get("account_id") or "")
            aid = str(item.get("arc_id") or "")
            if not acct or not aid:
                continue
            self._progress[(acct, aid)] = {
                "status": str(item.get("status") or "AVAILABLE"),
                "chapter_index": int(item.get("chapter_index", 0)),
                "selected_choice_id": str(item.get("selected_choice_id") or ""),
                "completed_chapters": [str(x) for x in (item.get("completed_chapters") or [])],
                "choices_history": dict(item.get("choices_history") or {}),
            }
        saved_unlocks = saved.get("unlocks") or {}
        if isinstance(saved_unlocks, dict):
            for acct, ulist in saved_unlocks.items():
                if acct and isinstance(ulist, list):
                    cleaned = sorted({str(u) for u in ulist if u})
                    if cleaned:
                        self._unlocks[str(acct)] = cleaned

    def _evaluate_objective(self, chapter: dict[str, Any], ship_id: str, account_id: str) -> tuple[bool, str]:
        world = self.world
        trade = getattr(world, "trade", None)
        sched = getattr(world, "scheduler", None)
        node = sched.nodes.get(ship_id) if sched is not None else None
        if node is None:
            return False, "Ship not found in universe"

        dock_st = str(node.docked_station_id) if (getattr(node, "fidelity", "") == "DOCKED" and node.docked_station_id) else ""
        eng = getattr(node, "engineering", None)
        fuel_kg = float(getattr(eng, "main_fuel_kg", 0.0) or 0.0)
        hull_int = float(getattr(eng, "hull_integrity", 1.0) or 1.0)
        prof_id = str(getattr(getattr(node, "profile", None), "profile_id", "") or "")
        kind = str(chapter.get("objective_kind") or "")

        if kind == "dock_station":
            tgt = str(chapter.get("target_station_id") or "")
            if dock_st == tgt:
                return True, "Objective met: docked at target station"
            return False, f"Dock {ship_id} at {tgt} first"

        if kind == "high_depot_or_haul":
            tgt = str(chapter.get("target_station_id") or "ceres_high_depot")
            if dock_st == tgt:
                return True, f"Objective met: docked at {tgt}"
            if trade is not None:
                done_ctr = any(
                    c.status in ("COMPLETED", "SETTLED") and c.assigned_ship_id == ship_id
                    for c in trade.contracts.values()
                )
                if done_ctr:
                    return True, "Objective met: freight contract delivered"
            mining = getattr(world, "mining", None)
            if mining is not None and float(getattr(mining, "total_extracted_kg_for", lambda _s: 0.0)(ship_id) or 0.0) >= 10.0:
                return True, "Objective met: belt mass extracted"
            return False, f"Dock at {tgt} or deliver 1 freight contract first"

        if kind == "ceres_reserve_or_profit":
            cargo_kg = float(trade.recompute_ship_cargo_mass(ship_id)) if trade is not None else 0.0
            if cargo_kg >= 100.0:
                return True, f"Objective met: carrying {cargo_kg:.0f} kg cargo"
            if dock_st.startswith("ceres_") and trade is not None:
                bal_cr = int(trade.wallets.get(trade.account_wallet_id(account_id), {}).get("balance_minor", 0)) / 100.0
                if bal_cr >= 500.0:
                    return True, f"Objective met: docked at Ceres with {bal_cr:.0f} Cr"
            return False, "Dock at a Ceres station with >= 500 Cr or carry >= 100 kg cargo"

        if kind == "ship_readiness":
            req_f = float(chapter.get("min_fuel_kg", 150.0))
            req_h = float(chapter.get("min_hull", 0.90))
            if hull_int >= req_h and fuel_kg >= req_f:
                return True, f"Objective met: hull {hull_int*100:.0f}%, fuel {fuel_kg:.0f} kg"
            return False, f"Need hull >= {req_h*100:.0f}% and fuel >= {req_f:.0f} kg"

        if kind == "comms_or_undock":
            if not dock_st:
                return True, "Objective met: ship deployed in orbit"
            comms = getattr(world, "comms", None)
            if comms is not None and any(str(m.sender_id) == ship_id for m in getattr(comms, "messages", [])):
                return True, "Objective met: comms hail queued"
            return False, "Send a Comms hail or undock into orbit"

        if kind == "navy_standing_or_contract":
            if trade is not None:
                st_map = trade.get_account_standing(account_id)
                navy_pts = int((st_map.get("coalition_navy") or {}).get("points", 0))
                if navy_pts >= 5:
                    return True, f"Objective met: Coalition Navy standing {navy_pts}"
                if any(c.status in ("COMPLETED", "SETTLED") for c in trade.contracts.values()):
                    return True, "Objective met: completed freight delivery"
            return False, "Reach Coalition Navy standing >= 5 or complete a freight delivery"

        if kind == "high_isp_torch":
            req_f = float(chapter.get("min_fuel_kg", 250.0))
            if prof_id in ("fusion_torch", "epstein_torch") and fuel_kg >= req_f:
                return True, f"Objective met: {prof_id} equipped with {fuel_kg:.0f} kg fuel"
            return False, f"Equip Fusion or Longburn drive and >= {req_f:.0f} kg main fuel"

        if kind == "survey_or_receipt":
            mining = getattr(world, "mining", None)
            if mining is not None:
                surv = sum(1 for d in getattr(mining, "deposits", {}).values() if account_id in getattr(d, "surveyed_by", set()))
                if surv >= 1:
                    return True, "Objective met: belt deposit surveyed"
            if trade is not None and getattr(trade, "custody_receipts", []):
                return True, "Objective met: custody ledger activity recorded"
            return False, "Survey an asteroid deposit or complete a trade/cargo action"

        if kind == "frontier_capable":
            if prof_id == "epstein_torch" and float(getattr(eng, "main_fuel_cap_kg", 0.0) or 0.0) >= 500.0:
                return True, "Objective met: Longburn drive deep-space fit ready"
            pbody = str(getattr(node, "primary_body_id", "ceres") or "ceres").lower()
            if pbody != "ceres":
                return True, f"Objective met: ship operating at {pbody}"
            return False, "Equip Longburn drive (>= 500 kg fuel cap) or travel beyond Ceres"

        if kind == "running_cold_check":
            from .stealth_and_consequences import compute_ship_stealth_profile

            rt = getattr(world, "runtime", None)
            reg = getattr(rt, "registry", None) if rt is not None else None
            rec = reg.get(ship_id) if reg is not None else None
            actor = getattr(rec, "actor", None) if rec is not None else None
            prof = compute_ship_stealth_profile(node, actor)
            if prof["running_cold"]:
                return True, f"Objective met: thermal signature COLD ({prof['drive_temp_k']:.0f} K)"
            return False, "Cut main drive, retract radiators, and cool drive so signature reads COLD"

        return False, "Unknown chapter objective"

    def get_state(self, *, account_id: str, ship_id: str) -> dict[str, Any]:
        arcs_out: list[dict[str, Any]] = []
        active_arc: dict[str, Any] | None = None
        for adef in STORY_ARC_DEFINITIONS:
            aid = str(adef["arc_id"])
            st = self._progress.get((account_id, aid)) or {
                "status": "AVAILABLE",
                "chapter_index": 0,
                "selected_choice_id": "",
                "completed_chapters": [],
                "choices_history": {},
            }
            chapters = adef["chapters"]
            status = str(st.get("status", "AVAILABLE"))
            ch_idx = int(st.get("chapter_index", 0))
            cur_ch = chapters[ch_idx] if (status == "ACTIVE" and 0 <= ch_idx < len(chapters)) else None
            obj_met = False
            obj_reason = ""
            if cur_ch is not None:
                obj_met, obj_reason = self._evaluate_objective(cur_ch, ship_id, account_id)

            row = {
                "arc_id": aid,
                "title": adef["title"],
                "faction_id": adef["faction_id"],
                "faction_name": adef["faction_name"],
                "summary": adef["summary"],
                "completion_unlock": str(adef.get("completion_unlock") or ""),
                "completion_unlock_label": str(adef.get("completion_unlock_label") or ""),
                "status": status,
                "chapter_index": ch_idx,
                "total_chapters": len(chapters),
                "completed_chapters": list(st.get("completed_chapters", [])),
                "selected_choice_id": str(st.get("selected_choice_id", "")),
                "current_chapter": (
                    {
                        "chapter_id": cur_ch["chapter_id"],
                        "title": cur_ch["title"],
                        "objective_hint": cur_ch["objective_hint"],
                        "objective_met": obj_met,
                        "objective_status": obj_reason,
                        "choices": list(cur_ch["choices"]),
                    }
                    if cur_ch is not None
                    else None
                ),
            }
            arcs_out.append(row)
            if status == "ACTIVE" and active_arc is None:
                active_arc = row

        uid_list = self.account_unlocks(account_id)
        journeys = self.world.ambient_events.civilian_watch.journey_cards(
            account_id, ship_id, self.world.runtime.clock.sim_time_ns,
        )
        return {
            "ok": True,
            "account_id": account_id,
            "ship_id": ship_id,
            "revision": int(self.revision),
            "unlock_ids": uid_list,
            "unlocks": [UNLOCK_DESCRIPTIONS[u] for u in uid_list if u in UNLOCK_DESCRIPTIONS],
            "active_arc": active_arc,
            "civilian_contacts": self.civilian_contact_notes(account_id, ship_id),
            "journey": next((row for row in journeys if row["arc_id"] == "ceres_last_shift"), None),
            "journeys": journeys,
            "arcs": arcs_out,
        }

    def start_arc(self, arc_id: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        adef = _arc_def_map().get(str(arc_id))
        if adef is None:
            return {"ok": False, "reason": "unknown_arc", "http_status": 404}
        key = (account_id, str(arc_id))
        st = self._progress.get(key)
        if st and st.get("status") == "COMPLETED":
            return {"ok": False, "reason": "arc_already_completed", "http_status": 409}
        if st and st.get("status") == "ACTIVE":
            return {"ok": True, "already_active": True, **self.get_state(account_id=account_id, ship_id=ship_id)}
        self._progress[key] = {
            "status": "ACTIVE",
            "chapter_index": 0,
            "selected_choice_id": str(adef["chapters"][0]["choices"][0]["choice_id"]),
            "completed_chapters": [],
            "choices_history": {},
        }
        self.revision += 1
        if self.on_mutated is not None:
            self.on_mutated()
        return {"ok": True, "started_arc_id": arc_id, **self.get_state(account_id=account_id, ship_id=ship_id)}

    def choose_option(self, arc_id: str, choice_id: str, *, account_id: str, ship_id: str) -> dict[str, Any]:
        adef = _arc_def_map().get(str(arc_id))
        if adef is None:
            return {"ok": False, "reason": "unknown_arc", "http_status": 404}
        key = (account_id, str(arc_id))
        st = self._progress.get(key)
        if not st or st.get("status") != "ACTIVE":
            return {"ok": False, "reason": "arc_not_active", "http_status": 409}
        ch_idx = int(st.get("chapter_index", 0))
        ch = adef["chapters"][ch_idx]
        if not any(str(c["choice_id"]) == str(choice_id) for c in ch["choices"]):
            return {"ok": False, "reason": "unknown_choice", "http_status": 400}
        st["selected_choice_id"] = str(choice_id)
        self.revision += 1
        if self.on_mutated is not None:
            self.on_mutated()
        return {"ok": True, "selected_choice_id": str(choice_id), **self.get_state(account_id=account_id, ship_id=ship_id)}

    def claim_chapter(
        self,
        arc_id: str,
        *,
        account_id: str,
        ship_id: str,
        choice_id: str | None = None,
    ) -> dict[str, Any]:
        adef = _arc_def_map().get(str(arc_id))
        if adef is None:
            return {"ok": False, "reason": "unknown_arc", "http_status": 404}
        key = (account_id, str(arc_id))
        st = self._progress.get(key)
        if not st or st.get("status") != "ACTIVE":
            return {"ok": False, "reason": "arc_not_active", "http_status": 409}
        ch_idx = int(st.get("chapter_index", 0))
        ch = adef["chapters"][ch_idx]

        use_cid = str(choice_id or st.get("selected_choice_id") or ch["choices"][0]["choice_id"])
        choice = next((c for c in ch["choices"] if str(c["choice_id"]) == use_cid), None)
        if choice is None:
            return {"ok": False, "reason": "unknown_choice", "http_status": 400}

        obj_met, obj_reason = self._evaluate_objective(ch, ship_id, account_id)
        if not obj_met:
            return {"ok": False, "reason": "objective_incomplete", "detail": obj_reason, "http_status": 409}

        trade = getattr(self.world, "trade", None)
        now_ns = int(self.world.runtime.clock.sim_time_ns)
        paid_cr = 0.0
        reward_minor = int(round(float(choice.get("reward_cr", 0.0)) * 100.0))
        if trade is not None and reward_minor > 0:
            src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in trade.wallets else ""
            if not src_wid:
                # Pick richest station wallet when running Ceres-only fixture
                best_bal = -1
                for wid, w in sorted(trade.wallets.items()):
                    if str(wid).startswith("wallet_station_") and int(w.get("balance_minor", 0)) > best_bal:
                        best_bal = int(w.get("balance_minor", 0))
                        src_wid = str(wid)
            if src_wid:
                avail = max(0, int(trade.wallets[src_wid].get("balance_minor", 0)) - 10_000)
                amt = min(reward_minor, avail)
                if amt > 0:
                    dst_wid = trade.account_wallet_id(account_id)
                    trade.ensure_wallet(dst_wid, owner_account_id=account_id)
                    sref = f"story_arc:{trade.universe_id}:{arc_id}:{ch['chapter_id']}:{account_id}"
                    ok_t, _ = trade._transfer_money(
                        debit_wallet_id=src_wid,
                        credit_wallet_id=dst_wid,
                        amount_minor=amt,
                        settlement_ref=sref,
                        reason=f"story_arc_chapter:{arc_id}:{ch['chapter_id']}",
                        epoch_ns=now_ns,
                    )
                    if ok_t:
                        paid_cr = amt / 100.0
                        trade._dirty_sql = True

        standing_pts = int(choice.get("standing_pts", 0))
        if trade is not None and standing_pts > 0 and hasattr(trade, "award_standing"):
            trade.award_standing(account_id, str(adef["faction_id"]), standing_pts)

        rival_fid = str(choice.get("rival_faction_id") or "").strip().lower()
        rival_delta = int(choice.get("rival_standing_delta", 0) or 0)
        if trade is not None and rival_fid and rival_delta != 0 and hasattr(trade, "award_standing"):
            trade.award_standing(account_id, rival_fid, rival_delta)

        heat_delta = int(choice.get("heat_delta", 0) or 0)
        heat_fid = str(choice.get("heat_faction_id") or rival_fid or "ceres_combine").strip().lower()
        if trade is not None and heat_delta != 0 and hasattr(trade, "adjust_faction_heat"):
            trade.adjust_faction_heat(account_id, heat_fid, heat_delta)

        granted_unlock: str | None = None
        st["completed_chapters"].append(str(ch["chapter_id"]))
        st["choices_history"][str(ch["chapter_id"])] = use_cid
        if ch_idx + 1 >= len(adef["chapters"]):
            st["status"] = "COMPLETED"
            st["chapter_index"] = len(adef["chapters"])
            st["selected_choice_id"] = ""
            u_id = str(adef.get("completion_unlock") or "").strip()
            if u_id:
                cur_u = set(self._unlocks.get(account_id, []))
                if u_id not in cur_u:
                    cur_u.add(u_id)
                    self._unlocks[account_id] = sorted(cur_u)
                    granted_unlock = u_id
        else:
            st["chapter_index"] = ch_idx + 1
            st["selected_choice_id"] = str(adef["chapters"][ch_idx + 1]["choices"][0]["choice_id"])
        self.revision += 1
        if self.on_mutated is not None:
            self.on_mutated()
        return {
            "ok": True,
            "claimed_chapter_id": str(ch["chapter_id"]),
            "choice_id": use_cid,
            "paid_cr": paid_cr,
            "standing_pts": standing_pts,
            "rival_faction_id": rival_fid or None,
            "rival_standing_delta": rival_delta,
            "heat_delta": heat_delta,
            "heat_faction_id": heat_fid if heat_delta != 0 else None,
            "granted_unlock": granted_unlock,
            "arc_completed": st["status"] == "COMPLETED",
            **self.get_state(account_id=account_id, ship_id=ship_id),
        }
