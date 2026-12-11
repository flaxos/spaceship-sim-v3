"""Authoritative Narrative Comms Director, branching radio hails, and black-box logs (Sprint 31 / ADR-035)."""
from __future__ import annotations

import copy

from .motion import dist

FACTIONS = (
    "tycho_union",
    "ceres_combine",
    "pallas_syndicate",
    "coalition_navy",
)


class NarrativeDirector:
    """Deterministic Python owner of in-flight radio hails, branching choices, faction standing, and black boxes."""

    def __init__(self, manifest: dict) -> None:
        cfg = manifest.get("narrative") or {}
        self.briefing: str = str(cfg.get("briefing") or manifest.get("title") or "")
        self.mission_id: str = str(cfg.get("mission_id") or manifest.get("scenario_id") or "")
        self.hails_cfg: list[dict] = [copy.deepcopy(h) for h in cfg.get("hails", ())]
        self.black_boxes_cfg: dict[str, dict] = {
            str(b["id"]): copy.deepcopy(b) for b in cfg.get("black_boxes", ())
        }

        self.triggered_hails: set[str] = set()
        self.resolved_hails: dict[str, str] = {}
        self.active_hail: dict | None = None
        self.comms_history: list[dict] = []
        self.reputation: dict[str, int] = {
            f: int((cfg.get("initial_reputation") or {}).get(f, 0)) for f in FACTIONS
        }
        self.flags: dict[str, object] = dict(cfg.get("initial_flags") or {})
        self.recovered_black_boxes: dict[str, dict] = {}
        self.ping_seen: bool = False
        self.breach_seen: bool = False
        self.pending_outcome: str | None = None

    def note_ping(self) -> None:
        self.ping_seen = True

    def _trigger_matches(self, trig: dict, tick: int, ships: dict, contacts: list, ship_list: list) -> bool:
        if not trig:
            return True
        if "tick_gte" in trig and tick < int(trig["tick_gte"]):
            return False
        if trig.get("sensor_ping") and not self.ping_seen:
            return False
        if trig.get("breach_detected"):
            has_breach = self.breach_seen or any(
                int(s.compartments.summary_metrics().get("breach_count", 0)) > 0
                or int(s.compartments.summary_metrics().get("vacuum_count", 0)) > 0
                for s in ship_list
            )
            if not has_breach:
                return False
        if "range_lte" in trig:
            rcfg = trig["range_lte"]
            tid = str(rcfg["target_id"])
            max_m = float(rcfg["m"])
            target = next((c for c in contacts if c["id"] == tid), None)
            if target is None:
                return False
            tpos = tuple(float(x) for x in target["position_m"])
            if not any(dist(s.motion.position, tpos) <= max_m for s in ship_list):
                return False
        if "target_subsystem_disabled" in trig:
            tcfg = trig["target_subsystem_disabled"]
            tid = str(tcfg["target_id"]) if isinstance(tcfg, dict) else str(tcfg)
            sub_name = str(tcfg.get("subsystem", "")) if isinstance(tcfg, dict) else ""
            target = next((c for c in contacts if c["id"] == tid), None)
            if target is None or "subsystems" not in target:
                return False
            nodes = target["subsystems"].nodes
            if sub_name:
                node = nodes.get(sub_name)
                if node is None or node.status not in ("OFFLINE", "DESTROYED"):
                    return False
            elif not any(n.status in ("OFFLINE", "DESTROYED") for n in nodes.values()):
                return False
        if "hard_latched" in trig:
            hl = trig["hard_latched"]
            want_berth = str(hl) if isinstance(hl, str) and hl else None
            if not any(
                s.docking.latched and (want_berth is None or (s.docking.berth and s.docking.berth.id == want_berth))
                for s in ship_list
            ):
                return False
        if "iff_mode" in trig:
            want_iff = str(trig["iff_mode"]).upper()
            if not any(s.iff_mode == want_iff for s in ship_list):
                return False
        if "tether_attached" in trig:
            want_tid = str(trig["tether_attached"])
            if not any(s.tether.state == "ATTACHED" and s.tether.target_id == want_tid for s in ship_list):
                return False
        if "black_box_recovered" in trig:
            if str(trig["black_box_recovered"]) not in self.recovered_black_boxes:
                return False
        if "flag_set" in trig:
            fcfg = trig["flag_set"]
            if isinstance(fcfg, dict):
                for fk, fv in fcfg.items():
                    if self.flags.get(str(fk)) != fv:
                        return False
            elif not self.flags.get(str(fcfg)):
                return False
        if "after_hail" in trig:
            ah = trig["after_hail"]
            hid = str(ah["hail_id"]) if isinstance(ah, dict) else str(ah)
            if hid not in self.resolved_hails:
                return False
            if isinstance(ah, dict) and "choice_id" in ah:
                if self.resolved_hails[hid] != str(ah["choice_id"]):
                    return False
        return True

    def _unlock_black_box(self, tick: int, box_id: str, ships: dict, events: list, method: str) -> bool:
        if box_id in self.recovered_black_boxes or box_id not in self.black_boxes_cfg:
            return False
        cfg = self.black_boxes_cfg[box_id]
        entry = {
            "id": box_id,
            "title": str(cfg.get("title", box_id)),
            "summary": str(cfg.get("summary", "")),
            "source_id": str(cfg.get("source_id", "")),
            "recovered_tick": int(tick),
            "method": method,
        }
        self.recovered_black_boxes[box_id] = entry
        for ship in ships.values():
            ship.add_alert(tick, "INFO", "black_box_recovered", f"Black Box recovered: {entry['title']}")
        primary = next(iter(ships.values()))
        events.append(primary.event(
            tick, "black_box_recovered",
            extra={"black_box_id": box_id, "title": entry["title"], "visibility": "global"},
        ))
        return True

    def _apply_effects(self, tick: int, ship, effects: dict, world, events: list) -> None:
        if not effects:
            return
        if "require_iff" in effects:
            req = str(effects["require_iff"]).upper()
            if ship.iff_mode != req or ship.iff_compromised:
                self._apply_effects(tick, ship, effects.get("fail_effects") or {}, world, events)
                return
        for cid, val in (effects.get("set_contact_hostile") or {}).items():
            c = world._find_contact(str(cid))
            if c is not None:
                c["hostile"] = bool(val)
        for cid, prof in (effects.get("set_contact_ai") or {}).items():
            c = world._find_contact(str(cid))
            if c is not None:
                c["ai_profile"] = prof
        for fac, delta in (effects.get("reputation") or {}).items():
            f_key = str(fac)
            self.reputation[f_key] = int(self.reputation.get(f_key, 0)) + int(delta)
        for fk, fv in (effects.get("set_flag") or {}).items():
            self.flags[str(fk)] = fv
        if effects.get("grant_credits"):
            ship.sector.credits += int(effects["grant_credits"])
        for bid in effects.get("unlock_black_box", ()):
            self._unlock_black_box(tick, str(bid), world.ships, events, "comms")
        if effects.get("alert"):
            acfg = effects["alert"]
            ship.add_alert(tick, str(acfg.get("severity", "INFO")), "narrative", str(acfg.get("text", "")))
        if effects.get("end_outcome"):
            self.pending_outcome = str(effects["end_outcome"])

    def _record_history(self, entry: dict) -> None:
        self.comms_history.append(entry)
        if len(self.comms_history) > 12:
            self.comms_history = self.comms_history[-12:]

    def step(self, tick: int, ships: dict, contacts: list, world, events: list) -> None:
        ship_list = list(ships.values())
        if not ship_list:
            return
        # Passive black-box recovery check (proximity <= 120 m, tether attached, or berth dock).
        for bid, bcfg in self.black_boxes_cfg.items():
            if bid in self.recovered_black_boxes:
                continue
            src_id = str(bcfg.get("source_id", ""))
            berth_id = str(bcfg.get("berth_id", ""))
            if src_id and any(s.tether.state == "ATTACHED" and s.tether.target_id == src_id for s in ship_list):
                self._unlock_black_box(tick, bid, ships, events, "tether")
                continue
            if berth_id and any(s.docking.latched and s.docking.berth and s.docking.berth.id == berth_id for s in ship_list):
                self._unlock_black_box(tick, bid, ships, events, "dock")
                continue
            if src_id:
                c = next((ct for ct in contacts if ct["id"] == src_id), None)
                if c is not None:
                    cpos = tuple(float(x) for x in c["position_m"])
                    prox_m = float(bcfg.get("proximity_m", 120.0))
                    if any(dist(s.motion.position, cpos) <= prox_m for s in ship_list):
                        self._unlock_black_box(tick, bid, ships, events, "proximity")

        # Timed countdown on active hail
        if self.active_hail is not None and self.active_hail.get("ticks_left") is not None:
            self.active_hail["ticks_left"] -= 1
            if self.active_hail["ticks_left"] <= 0:
                hid = self.active_hail["id"]
                t_choice = str(self.active_hail.get("timeout_choice") or (self.active_hail["choices"][0]["id"] if self.active_hail["choices"] else "timeout"))
                primary = ship_list[0]
                self.apply_hail_reply(tick, primary, None, "comms", hid, t_choice, world, events, timed_out=True)

        # Activate next eligible hail when channel is clear
        if self.active_hail is None:
            for hcfg in self.hails_cfg:
                hid = str(hcfg["id"])
                if hid in self.triggered_hails:
                    continue
                if self._trigger_matches(hcfg.get("trigger") or {}, tick, ships, contacts, ship_list):
                    self.triggered_hails.add(hid)
                    t_ticks = hcfg.get("timeout_ticks")
                    choices = [
                        {"id": str(ch["id"]), "label": str(ch["label"]), "effects": copy.deepcopy(ch.get("effects") or {})}
                        for ch in hcfg.get("choices", ())
                    ]
                    self.active_hail = {
                        "id": hid,
                        "sender": str(hcfg.get("sender", "UNKNOWN")),
                        "faction": str(hcfg.get("faction", "")),
                        "text": str(hcfg.get("text", "")),
                        "triggered_tick": int(tick),
                        "ticks_left": int(t_ticks) if t_ticks is not None else None,
                        "timeout_ticks": int(t_ticks) if t_ticks is not None else None,
                        "timeout_choice": hcfg.get("timeout_choice"),
                        "choices": choices,
                    }
                    self._record_history({
                        "id": hid,
                        "sender": self.active_hail["sender"],
                        "text": self.active_hail["text"],
                        "tick": int(tick),
                        "choice": None,
                    })
                    for s in ship_list:
                        s.add_alert(tick, "WARNING" if t_ticks else "INFO", "hail_received",
                                    f"HAIL [{self.active_hail['sender']}]: {self.active_hail['text']}")
                    events.append(ship_list[0].event(
                        tick, "hail_received",
                        extra={"hail_id": hid, "sender": self.active_hail["sender"], "visibility": "global"},
                    ))
                    break

    def apply_hail_reply(self, tick: int, ship, session: str | None, seat: str,
                         hail_id: str, choice_raw, world, events: list, *, timed_out: bool = False) -> str | None:
        if self.active_hail is None:
            return "no_active_hail"
        if hail_id not in ("ACTIVE", "", self.active_hail["id"]):
            return f"unknown_hail:{hail_id}"
        choices = self.active_hail["choices"]
        chosen = None
        if isinstance(choice_raw, int) or (isinstance(choice_raw, str) and choice_raw.isdigit()):
            idx = int(choice_raw) - 1
            if 0 <= idx < len(choices):
                chosen = choices[idx]
        if chosen is None:
            cs = str(choice_raw)
            for ch in choices:
                if ch["id"] == cs:
                    chosen = ch
                    break
        if chosen is None:
            return f"unknown_hail_choice:{choice_raw}"

        hid = self.active_hail["id"]
        cid = chosen["id"]
        self.resolved_hails[hid] = cid
        for h in reversed(self.comms_history):
            if h["id"] == hid:
                h["choice"] = f"{cid} (TIMEOUT)" if timed_out else cid
                break
        self._apply_effects(tick, ship, chosen.get("effects") or {}, world, events)
        self.active_hail = None
        events.append(ship.event(
            tick, "hail_resolved", session=session, seat=seat,
            extra={"hail_id": hid, "choice": cid, "timed_out": timed_out, "visibility": "global"},
        ))
        return None

    def snapshot_for(self, ship) -> dict:
        active = None
        if self.active_hail is not None:
            active = {
                "id": self.active_hail["id"],
                "sender": self.active_hail["sender"],
                "faction": self.active_hail["faction"],
                "text": self.active_hail["text"],
                "triggered_tick": self.active_hail["triggered_tick"],
                "ticks_left": self.active_hail["ticks_left"],
                "timeout_ticks": self.active_hail["timeout_ticks"],
                "choices": [{"id": c["id"], "label": c["label"]} for c in self.active_hail["choices"]],
            }
        return {
            "narrative_mission_id": self.mission_id,
            "narrative_briefing": self.briefing,
            "active_hail": active,
            "comms_history": [dict(h) for h in self.comms_history],
            "black_boxes": [dict(v) for v in self.recovered_black_boxes.values()],
            "reputation": dict(self.reputation),
            "narrative_flags": dict(self.flags),
        }

    def export_state(self) -> dict:
        return {
            "triggered_hails": sorted(self.triggered_hails),
            "resolved_hails": dict(self.resolved_hails),
            "active_hail": copy.deepcopy(self.active_hail),
            "comms_history": copy.deepcopy(self.comms_history),
            "reputation": dict(self.reputation),
            "flags": copy.deepcopy(self.flags),
            "recovered_black_boxes": copy.deepcopy(self.recovered_black_boxes),
            "ping_seen": self.ping_seen,
            "breach_seen": self.breach_seen,
            "pending_outcome": self.pending_outcome,
        }

    def restore_state(self, data: dict) -> None:
        self.triggered_hails = {str(x) for x in data.get("triggered_hails", ())}
        self.resolved_hails = {str(k): str(v) for k, v in (data.get("resolved_hails") or {}).items()}
        self.active_hail = copy.deepcopy(data.get("active_hail"))
        self.comms_history = copy.deepcopy(list(data.get("comms_history") or ()))
        for fac in FACTIONS:
            if fac in (data.get("reputation") or {}):
                self.reputation[fac] = int(data["reputation"][fac])
        self.flags = copy.deepcopy(dict(data.get("flags") or {}))
        self.recovered_black_boxes = copy.deepcopy(dict(data.get("recovered_black_boxes") or {}))
        self.ping_seen = bool(data.get("ping_seen", False))
        self.breach_seen = bool(data.get("breach_seen", False))
        self.pending_outcome = data.get("pending_outcome")
