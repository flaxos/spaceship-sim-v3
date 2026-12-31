"""Persistent Universe Cockpit Atmosphere, Radio Chatter & Payoff Cards (Track G · F-02, ADR-157).

Provides lightweight, in-memory, strictly Fog-of-War-safe bridge atmosphere per ship:
  - Contextual Port Control & Belter radio chatter (`chatter`, max 12/ship, >= 45 s sim cooldown)
  - Live Watch-Officer bridge callouts derived from real ship thresholds (`callouts`, max 8/ship)
  - Structured Payoff & Debrief cards (`PAYDAY`, `ARRIVAL`, `COMBAT_DEBRIEF`, max 8/ship)
    emitted authoritatively on contract delivery, trade profit, docking/arrival, story arc
    claims, career opener graduation, combat kills, salvage, and hail resolutions.

All player-facing strings follow `docs/LORE_AND_COPY_GUIDE.md` (zero raw BCI:/SOL_ICRF tags,
zero banned AI-slop/internal jargon).
"""
from __future__ import annotations

from collections import deque
from typing import Any

from .clock import NS_PER_SECOND

MAX_CHATTER_PER_SHIP = 12
MAX_CALLOUTS_PER_SHIP = 8
MAX_PAYOFFS_PER_SHIP = 8
CHATTER_COOLDOWN_NS = 45 * NS_PER_SECOND

_CHATTER_LINES: dict[str, tuple[tuple[str, str], ...]] = {
    "docked": (
        ("PORT CONTROL", "{ship}, berth clamps holding firm. Keep reaction mass vented clear of the service collar."),
        ("BELT RELAY", "Cargo tugs queuing on the outer ring — verify your manifest before calling for departure."),
        ("DOCK OPS", "Refuel lines pressurized and clear. Watch the beacon lane when you cast off, {ship}."),
    ),
    "transit": (
        ("TRAFFIC CONTROL", "{ship}, transit corridor clear. Stay centered on your plotted burn lane."),
        ("BELT RELAY", "Long-range freighter crossing high lane in twenty minutes — keep transponders lit."),
        ("NAV WATCH", "Braking flip window ahead. Secure loose gear before turning the stern forward."),
    ),
    "approach": (
        ("PORT CONTROL", "{ship}, approach beacon acquired. Hold closing speed inside docking collar limits."),
        ("DOCK OPS", "Approach lights green on your assigned collar. Match roll before closing the final forty meters."),
    ),
    "mining": (
        ("PROSPECTOR NET", "Belt sector clear of heavy rock drift. Confirm ice mass readings before cutting loose."),
        ("BELT RELAY", "Refinery hoppers paying steady for clean water ice along the inner ring today."),
    ),
    "deep_sol": (
        ("DEEP RELAY", "Sol traffic advisory: long-haul lanes open; expect light-delay on distant station hails."),
        ("NAV WATCH", "Deep cruise steady. Radiators holding heatsink nominal while on the torch lane."),
    ),
}


class CockpitAtmosphereFeed:
    """Pure in-memory bounded ring buffers for bridge radio chatter, Watch-Officer callouts & payoff cards."""

    def __init__(self, world: Any) -> None:
        self.world = world
        self._chatter: dict[str, deque[dict[str, Any]]] = {}
        self._last_chatter_ns: dict[str, int] = {}
        self._chatter_cursor: dict[str, int] = {}
        self._payoffs: dict[str, deque[dict[str, Any]]] = {}
        self._acked_card_ids: dict[str, set[str]] = {}
        self._card_seq: int = 0
        self._revision: int = 0

    def reset(self) -> None:
        self._chatter.clear()
        self._last_chatter_ns.clear()
        self._chatter_cursor.clear()
        self._payoffs.clear()
        self._acked_card_ids.clear()
        self._card_seq = 0
        self._revision += 1

    def _ship_label(self, ship_id: str) -> str:
        return str(ship_id).replace("_", "-").title()

    def _context_for_ship(self, ship_id: str) -> str:
        sched = getattr(self.world, "scheduler", None)
        node = sched.nodes.get(ship_id) if sched is not None else None
        if node is None:
            return "docked"
        if getattr(node, "fidelity", "") == "DOCKED":
            return "docked"
        pbody = str(getattr(node, "primary_body_id", "ceres") or "ceres").lower()
        if pbody == "sol":
            return "deep_sol"
        aut = getattr(self.world, "autonomy", None)
        plan = aut.active_plan_for_ship(ship_id) if (aut is not None and hasattr(aut, "active_plan_for_ship")) else None
        if plan is not None:
            ph = str(getattr(plan, "phase", "") or "").upper()
            if ph in ("APPROACH", "DOCK", "DOCKING", "BRAKE", "BRAKING"):
                return "approach"
            return "transit"
        return "mining" if pbody in ("ceres", "vesta", "pallas") else "transit"

    def _hub_chatter_override(self, ship_id: str, ctx: str, idx: int) -> tuple[str, str] | None:
        """Return grounded regional hub chatter from recurring port personnel when docked or approaching."""
        if ctx not in ("docked", "approach"):
            return None
        sched = getattr(self.world, "scheduler", None)
        trade = getattr(self.world, "trade", None)
        node = sched.nodes.get(ship_id) if sched is not None else None
        if node is None or trade is None or not hasattr(trade, "station_industry_status"):
            return None
        st_id = str(getattr(node, "docked_station_id", "") or "")
        if not st_id:
            aut = getattr(self.world, "autonomy", None)
            ap = aut.active_plan_for_ship(ship_id) if (aut is not None and hasattr(aut, "active_plan_for_ship")) else None
            if ap is not None:
                st_id = str(getattr(getattr(ap, "candidate", None), "dest_station_id", "") or "")
        if not st_id:
            return None
        from .sol_hubs import build_hub_bulletin
        hub = build_hub_bulletin(trade, st_id, world=self.world)
        if not hub.get("ok") or hub.get("hub_id") == "sol":
            return None
        chars = hub.get("characters") or []
        lead = chars[idx % len(chars)] if chars else {"name": hub["station_name"], "desk": "Port Control"}
        sender = f"{lead['name']} · {lead['desk']}".upper()
        news = hub.get("news_items") or []
        if news and idx % 2 == 0:
            item = news[0]
            return sender, f"{self._ship_label(ship_id)}, {item['headline']} {item['detail']}"
        tr = hub.get("traffic") or {}
        return (
            sender,
            f"{self._ship_label(ship_id)}, {hub['station_name']} ({hub['hub_name']}) — "
            f"{tr.get('docked_count', 0)} docked, {tr.get('inbound_count', 0)} inbound. {hub['tagline']}",
        )

    def maybe_emit_chatter(self, ship_id: str, now_ns: int, *, force: bool = False) -> dict[str, Any] | None:
        sid = str(ship_id)
        last_ns = self._last_chatter_ns.get(sid)
        if not force and last_ns is not None and (int(now_ns) - int(last_ns)) < CHATTER_COOLDOWN_NS:
            return None
        ctx = self._context_for_ship(sid)
        pool = _CHATTER_LINES.get(ctx, _CHATTER_LINES["docked"])
        idx = self._chatter_cursor.get(sid, 0)
        override = self._hub_chatter_override(sid, ctx, idx)
        if override is not None:
            sender, text = override
        else:
            sender, tpl = pool[idx % len(pool)]
            text = tpl.format(ship=self._ship_label(sid))
        self._chatter_cursor[sid] = idx + 1
        self._last_chatter_ns[sid] = int(now_ns)
        entry = {
            "id": f"cht_{sid}_{idx + 1}",
            "context": ctx,
            "sender": sender,
            "text": text,
            "sim_time_ns": str(int(now_ns)),
        }
        dq = self._chatter.setdefault(sid, deque(maxlen=MAX_CHATTER_PER_SHIP))
        dq.append(entry)
        self._revision += 1
        return entry

    def _live_callouts(self, ship_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        sched = getattr(self.world, "scheduler", None)
        node = sched.nodes.get(ship_id) if sched is not None else None
        if node is None:
            return out
        eng = getattr(node, "engineering", None)
        if eng is not None:
            fuel_kg = float(getattr(eng, "main_fuel_kg", 0.0) or 0.0)
            fuel_cap = max(1.0, float(getattr(eng, "main_fuel_cap_kg", 1.0) or 1.0))
            frac = fuel_kg / fuel_cap
            if frac < 0.25:
                out.append({
                    "id": "co_low_fuel",
                    "officer": "ENGINEER",
                    "level": "WARN",
                    "text": f"Propellant down to {frac * 100.0:.0f}% ({fuel_kg:.0f} kg). Refuel at next berth.",
                })
            temp_k = float(getattr(eng, "drive_temp_k", 0.0) or 0.0)
            if temp_k > 900.0:
                out.append({
                    "id": "co_heatsink",
                    "officer": "ENGINEER",
                    "level": "WARN",
                    "text": f"Drive heatsink running hot ({temp_k:.0f} K). Ease throttle or extend radiators.",
                })
            hull = float(getattr(eng, "hull_integrity", 1.0) or 1.0)
            if hull < 0.75:
                out.append({
                    "id": "co_hull",
                    "officer": "DAMAGE CONTROL",
                    "level": "WARN",
                    "text": f"Hull integrity at {hull * 100.0:.0f}%. Plot drydock repair when clear.",
                })
            d_wear = float(getattr(eng, "drive_wear", 0.0) or 0.0)
            if d_wear >= 0.45:
                out.append({
                    "id": "co_drive_wear",
                    "officer": "ENGINEER",
                    "level": "WARN",
                    "text": f"Main drive wear at {d_wear * 100.0:.0f}% — thrust margin reduced. Schedule dockyard overhaul.",
                })
            water_kg = float(getattr(eng, "water_kg", 100.0) or 0.0)
            food_kg = float(getattr(eng, "food_kg", 90.0) or 0.0)
            if water_kg < 25.0 or food_kg < 20.0:
                out.append({
                    "id": "co_provisions",
                    "officer": "CREW WATCH",
                    "level": "WARN",
                    "text": f"Provisions low (water {water_kg:.0f} kg, rations {food_kg:.0f} kg). Resupply at next berth.",
                })
            drive_fam = str(getattr(getattr(node, "profile", None), "family", "")).upper()
            pel_kg = float(getattr(eng, "fusion_pellets_kg", 12.0) or 0.0)
            if drive_fam in ("FUSION_TORCH", "EPSTEIN_TORCH") and pel_kg < 2.0:
                out.append({
                    "id": "co_he3_low",
                    "officer": "ENGINEER",
                    "level": "WARN",
                    "text": f"D-He3 fusion pellets low ({pel_kg:.2f} kg). Refuel pellets before deep-Sol burn.",
                })
            rad_msv = float(getattr(eng, "radiation_dose_msv", 0.0) or 0.0)
            if rad_msv >= 100.0:
                out.append({
                    "id": "co_rad_belt",
                    "officer": "MEDIC",
                    "level": "WARN",
                    "text": f"Crew radiation dose at {rad_msv:.0f} mSv. Run anti-rad treatment or clear planetary belt.",
                })
            sfat = float(getattr(eng, "structural_fatigue", 0.0) or 0.0)
            if sfat >= 0.45:
                out.append({
                    "id": "co_struct_fatigue",
                    "officer": "ENGINEER",
                    "level": "WARN",
                    "text": f"High-G airframe fatigue at {sfat * 100.0:.0f}%. Schedule hull or drive overhaul.",
                })
        crew_dir = getattr(self.world, "crew_ops", None)
        if crew_dir is not None and hasattr(crew_dir, "crew_readiness_for_ship"):
            cr_r = crew_dir.crew_readiness_for_ship(ship_id)
            if int(cr_r.get("crew_shortfall", 0)) > 0:
                out.append({
                    "id": "co_undercrewed",
                    "officer": "COMMAND",
                    "level": "WARN",
                    "text": f"Undercrewed vessel ({cr_r.get('active_crew', 1)}/{cr_r.get('min_crew', 2)} min crew). Hire relief hands at dock.",
                })
        pax_dir = getattr(self.world, "passengers", None)
        if pax_dir is not None:
            div_m = next((m for m in pax_dir.manifests.values() if m.status == "DIVERTED"), None)
            if div_m is not None:
                st_lbl = str(div_m.diverted_station_id or "berth").replace("_", " ").title()
                out.append({
                    "id": f"co_pax_rescue_{div_m.manifest_id}",
                    "officer": "PORT CONTROL",
                    "level": "INFO",
                    "text": f"{div_m.pax_count} diverted passengers awaiting rescue pickup at {st_lbl}.",
                })
        aut = getattr(self.world, "autonomy", None)
        plan = aut.active_plan_for_ship(ship_id) if (aut is not None and hasattr(aut, "active_plan_for_ship")) else None
        if plan is not None:
            ph = str(getattr(plan, "phase", "") or "").upper()
            if ph in ("FLIP", "FLIP_WAIT", "BRAKE", "BRAKING"):
                out.append({
                    "id": "co_flip",
                    "officer": "HELM",
                    "level": "INFO",
                    "text": "Flip-and-burn braking phase active. Holding deceleration vector to target.",
                })
            elif ph in ("APPROACH", "DOCK", "DOCKING"):
                out.append({
                    "id": "co_approach",
                    "officer": "HELM",
                    "level": "INFO",
                    "text": "Final approach corridor active. Monitoring closing speed and collar alignment.",
                })
        comms = getattr(self.world, "comms", None)
        if comms is not None and hasattr(comms, "active_hail_for_ship"):
            ah = comms.active_hail_for_ship(ship_id)
            if ah is not None:
                out.append({
                    "id": f"co_hail_{ah.hail_id}",
                    "officer": "COMMS",
                    "level": "WARN",
                    "text": f"Incoming hail from {ah.sender} — open Comms Deck to respond.",
                })
        return out[:MAX_CALLOUTS_PER_SHIP]

    def emit_payoff(
        self,
        ship_id: str,
        *,
        kind: str,
        title: str,
        subtitle: str,
        metrics: list[dict[str, str]] | None = None,
        accent: str = "green",
        epoch_ns: int | None = None,
    ) -> dict[str, Any]:
        """Record a structured PAYDAY, ARRIVAL, or COMBAT_DEBRIEF card for `ship_id`."""
        sid = str(ship_id)
        k_norm = str(kind or "PAYDAY").upper()
        if k_norm not in ("PAYDAY", "ARRIVAL", "COMBAT_DEBRIEF"):
            k_norm = "PAYDAY"
        self._card_seq += 1
        now_ns = int(getattr(getattr(getattr(self.world, "runtime", None), "clock", None), "sim_time_ns", 0) or 0)
        card = {
            "card_id": f"pf_{self._card_seq}",
            "kind": k_norm,
            "title": str(title)[:96],
            "subtitle": str(subtitle)[:180],
            "metrics": [
                {"label": str(m.get("label", ""))[:24], "value": str(m.get("value", ""))[:32]}
                for m in (metrics or ())[:4]
                if isinstance(m, dict)
            ],
            "accent": str(accent if accent in ("green", "teal", "amber", "danger") else "green"),
            "sim_time_ns": str(now_ns if epoch_ns is None else int(epoch_ns)),
        }
        dq = self._payoffs.setdefault(sid, deque(maxlen=MAX_PAYOFFS_PER_SHIP))
        dq.append(card)
        self._revision += 1
        return dict(card)

    def ack_payoff(self, ship_id: str, card_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        cid = str(card_id or "").strip()
        if not cid:
            return {"ok": False, "reason": "card_id_required", "http_status": 400}
        acked = self._acked_card_ids.setdefault(sid, set())
        acked.add(cid)
        if len(acked) > 64:
            # Keep bounded to currently buffered cards
            live_ids = {c["card_id"] for c in self._payoffs.get(sid, ())}
            acked.intersection_update(live_ids)
        self._revision += 1
        return {"ok": True, "ship_id": sid, "acked_card_id": cid}

    def snapshot_for_ship(self, ship_id: str, now_ns: int) -> dict[str, Any]:
        sid = str(ship_id)
        self.maybe_emit_chatter(sid, int(now_ns), force=(sid not in self._chatter))
        acked = self._acked_card_ids.get(sid, set())
        cards = [dict(c) for c in self._payoffs.get(sid, ()) if c["card_id"] not in acked]
        callouts = self._live_callouts(sid)
        chatter = [dict(c) for c in self._chatter.get(sid, ())]
        latest_ticker = (
            f"{callouts[0]['officer']}: {callouts[0]['text']}"
            if callouts
            else (f"{chatter[-1]['sender']}: {chatter[-1]['text']}" if chatter else "")
        )
        return {
            "ok": True,
            "ship_id": sid,
            "revision": int(self._revision),
            "ticker": latest_ticker,
            "chatter": list(reversed(chatter)),
            "callouts": callouts,
            "payoff_cards": list(reversed(cards)),
            "latest_payoff": cards[-1] if cards else None,
        }
