"""Deterministic per-seat AI Watch-Officers yielding immediately to human seat claims."""

from .motion import norm, sub

VALID_WATCH_SEATS = ("helm", "engineering", "ops", "command", "tactical")
VALID_WATCH_DOCTRINES = ("CONSERVATIVE", "AGGRESSIVE", "STEALTH")


class WatchOfficerRoster:
    """Autonomous per-seat officer doctrine state machine executing solely via wire-equivalent intents."""

    def __init__(
        self,
        enabled_seats=("helm",),
        *,
        salvo_hold_until_tick: int = 0,
        designate_hold_until_tick: int = 0,
        tuning: dict | None = None,
    ):
        self.enabled_seats = tuple(s for s in enabled_seats if s in VALID_WATCH_SEATS)
        self.salvo_hold_until_tick = int(salvo_hold_until_tick or 0)
        self.designate_hold_until_tick = int(designate_hold_until_tick or 0)
        self.tuning: dict = dict(tuning) if isinstance(tuning, dict) else {}
        self.officers = {
            seat: {
                "enabled": False,
                "doctrine": "CONSERVATIVE",
                "active": False,
                "last_action": "",
                "last_tick": 0,
            }
            for seat in self.enabled_seats
        }

    def configure(self, seat: str, enabled: bool, doctrine: str | None = None) -> dict:
        key = str(seat).lower()
        if key not in self.officers:
            raise ValueError(f"unknown_seat:{seat}")
        entry = self.officers[key]
        if doctrine is not None:
            doc = str(doctrine).upper()
            if doc not in VALID_WATCH_DOCTRINES:
                raise ValueError(f"invalid_doctrine:{doctrine}")
            entry["doctrine"] = doc
        entry["enabled"] = bool(enabled)
        if not entry["enabled"]:
            entry["active"] = False
            entry["last_action"] = "disabled"
        else:
            entry["last_action"] = f"armed:{entry['doctrine'].lower()}"
        return dict(entry)

    def is_enabled(self, seat: str) -> bool:
        entry = self.officers.get(str(seat).lower())
        return bool(entry and entry["enabled"])

    def is_active(self, seat: str) -> bool:
        entry = self.officers.get(str(seat).lower())
        return bool(entry and entry["enabled"] and entry["active"])

    def doctrine(self, seat: str) -> str:
        entry = self.officers.get(str(seat).lower())
        return str(entry["doctrine"]) if entry else "CONSERVATIVE"

    def on_human_claim(self, seat: str) -> str | None:
        key = str(seat).lower()
        entry = self.officers.get(key)
        if not entry:
            return None
        was_active = bool(entry["enabled"] or entry["active"])
        prior_doc = str(entry["doctrine"]) if was_active else None
        entry["active"] = False
        if entry["enabled"]:
            entry["last_action"] = "yielded_to_human"
        return prior_doc

    def _nearest_hostile(self, ship):
        best_id = None
        best_tr = None
        best_dist = float("inf")
        for tid, tr in ship.tracks.items():
            if not tr.get("hostile") or tr.get("lost") or tr.get("position_m") is None:
                continue
            d = float(tr.get("range_m") or norm(sub(tuple(tr["position_m"]), ship.motion.position)))
            if d < best_dist:
                best_dist = d
                best_id = tid
                best_tr = tr
        return best_id, best_tr, best_dist

    def _worst_deck_issue(self, ship):
        worst_fire = None
        worst_breach = None
        fire_max = 0.0
        for name, deck in ship.compartments.compartments.items():
            if deck.fire_level > fire_max:
                fire_max = deck.fire_level
                worst_fire = name
            if deck.breach_rate > 0.05 and worst_breach is None:
                worst_breach = name
        return worst_fire, fire_max, worst_breach

    def _worst_damaged_subsys(self, ship):
        best_k = None
        best_h = 0.75
        for key, node in ship.subsystems.nodes.items():
            if node.status != "DESTROYED" and node.health > 0.0 and node.health < best_h:
                best_h = node.health
                best_k = key
        return best_k

    def step_plan(self, tick: int, ship, world) -> list[dict]:
        """Return bounded deterministic actions for unclaimed watch-officer seats."""
        if ship.subsystems.mission_kill():
            for entry in self.officers.values():
                entry["active"] = False
            return []

        planned = []
        seats = ship.pilot.seats
        for seat in self.enabled_seats:
            entry = self.officers[seat]
            if not entry["enabled"] or seats.get(seat) is not None:
                entry["active"] = False
                continue
            entry["active"] = True
            cadence = max(5, int(self.tuning.get("decision_cadence_ticks", 15)))
            if tick % cadence != 0:
                continue
            doc = entry["doctrine"]
            hostile_id, _, hostile_dist = self._nearest_hostile(ship)

            if seat == "engineering":
                act = self._plan_engineering(tick, ship, doc, hostile_id)
                if act is not None:
                    entry["last_action"] = act["summary"]
                    entry["last_tick"] = tick
                    planned.append(act)
            elif seat == "ops":
                act = self._plan_ops(tick, ship, doc, hostile_id, hostile_dist)
                if act is not None:
                    entry["last_action"] = act["summary"]
                    entry["last_tick"] = tick
                    planned.append(act)
            elif seat == "command":
                act = self._plan_command(tick, ship, doc, hostile_id, hostile_dist)
                if act is not None:
                    entry["last_action"] = act["summary"]
                    entry["last_tick"] = tick
                    planned.append(act)
            elif seat == "helm":
                act = self._plan_helm(tick, ship, doc, hostile_id, hostile_dist)
                if act is not None:
                    entry["last_action"] = act["summary"]
                    entry["last_tick"] = tick
                    planned.append(act)
        return planned

    def _plan_engineering(self, tick, ship, doc, hostile_id):
        sys = ship.systems
        fire_deck, fire_val, breach_deck = self._worst_deck_issue(ship)
        if doc == "STEALTH":
            vent_margin_k = float(self.tuning.get("stealth_heatsink_vent_margin_k", 35.0))
            stealth_cap = float(self.tuning.get("stealth_reactor_cap", 0.65))
            hot_sink = sys.heatsink_temp_k >= sys.heatsink_max_k - vent_margin_k
            if not hot_sink and sys.radiator_deployed:
                return {"kind": "engineering", "seat": "engineering", "action": "radiator_deploy", "params": {"deployed": False}, "summary": "retract_radiators"}
            if hot_sink and not sys.radiator_deployed:
                return {"kind": "engineering", "seat": "engineering", "action": "radiator_deploy", "params": {"deployed": True}, "summary": "vent_heatsink"}
            if abs(sys.reactor_cap - stealth_cap) > 0.05:
                return {"kind": "engineering", "seat": "engineering", "action": "reactor_cap", "params": {"fraction": stealth_cap}, "summary": f"stealth_power_{int(round(stealth_cap * 100))}"}
        else:
            if not sys.radiator_deployed:
                return {"kind": "engineering", "seat": "engineering", "action": "radiator_deploy", "params": {"deployed": True}, "summary": "deploy_radiators"}
            if sys.drive_temp_k >= sys.t_warn_k - 20.0 and sys.radiator_mode != "COOL_PURGE":
                return {"kind": "engineering", "seat": "engineering", "action": "radiator_mode", "params": {"mode": "COOL_PURGE"}, "summary": "coolant_purge"}

        if fire_deck and fire_val >= 0.35 and not ship.compartments.compartments[fire_deck].vent_open:
            return {"kind": "engineering", "seat": "engineering", "action": "vent_comp", "params": {"target": fire_deck, "vent": True}, "summary": f"vent_{fire_deck}"}
        dc_tgt = fire_deck or breach_deck
        if dc_tgt and ship.compartments.last_dc_deck != dc_tgt:
            return {"kind": "engineering", "seat": "engineering", "action": "dc_send", "params": {"target": dc_tgt}, "summary": f"dc_{dc_tgt}"}
        if sys.active_patch is None:
            dmg_sub = self._worst_damaged_subsys(ship)
            if dmg_sub:
                return {"kind": "engineering", "seat": "engineering", "action": "field_patch", "params": {"target": dmg_sub}, "summary": f"patch_{dmg_sub}"}
        if doc == "AGGRESSIVE":
            if hostile_id and not sys.overdrive and sys.drive_temp_k < sys.t_warn_k - 60.0 and sys.reactor_cap >= 0.9:
                return {"kind": "engineering", "seat": "engineering", "action": "overdrive", "params": {"enabled": True}, "summary": "overdrive_on"}
            if (not hostile_id or sys.drive_temp_k >= sys.t_warn_k - 25.0) and sys.overdrive:
                return {"kind": "engineering", "seat": "engineering", "action": "overdrive", "params": {"enabled": False}, "summary": "overdrive_off"}
            if sys.reactor_cap < 0.99:
                return {"kind": "engineering", "seat": "engineering", "action": "reactor_cap", "params": {"fraction": 1.0}, "summary": "reactor_100"}
        return None

    def _plan_ops(self, tick, ship, doc, hostile_id, hostile_dist):
        pdc_close_m = float(self.tuning.get("pdc_close_defence_m", 1800.0))
        salvo_range_m = float(self.tuning.get("salvo_engage_range_m", 6500.0))
        rocket_range_m = float(self.tuning.get("rocket_salvo_range_m", 2600.0))
        incoming_close = any(
            norm(sub(tuple(s["position_m"]), ship.motion.position)) <= pdc_close_m
            for s in ship.salvos if s.get("active", True)
        )
        if doc == "STEALTH":
            if ship.sensors.mode != "PASSIVE":
                return {"kind": "ops", "seat": "ops", "action": "sensor_mode", "params": {"mode": "PASSIVE"}, "summary": "sensor_passive"}
            if ship.policy.policy != "SILENT_COAST":
                return {"kind": "ops", "seat": "ops", "action": "set_policy", "params": {"policy": "SILENT_COAST", "target_id": None}, "summary": "policy_silent"}
            if not ship.iff_compromised and ship.iff_mode != "DARK":
                return {"kind": "ops", "seat": "ops", "action": "set_iff", "params": {"mode": "DARK"}, "summary": "iff_dark"}
            want_pdc = "INTERCEPT" if incoming_close else "HOLD"
            if ship.pdc.mode != want_pdc:
                return {"kind": "ops", "seat": "ops", "action": "set_pdc_mode", "params": {"mode": want_pdc}, "summary": f"pdc_{want_pdc.lower()}"}
            return None

        if doc == "AGGRESSIVE":
            if ship.sensors.mode != "ACTIVE":
                return {"kind": "ops", "seat": "ops", "action": "sensor_mode", "params": {"mode": "ACTIVE"}, "summary": "sensor_active"}
            if ship.pdc.mode != "BOTH":
                return {"kind": "ops", "seat": "ops", "action": "set_pdc_mode", "params": {"mode": "BOTH"}, "summary": "pdc_both"}
            if incoming_close and ship.systems.cm_ammo > 0 and len(ship.salvos) > 0 and tick % 45 == 0:
                return {"kind": "ops", "seat": "ops", "action": "launch_countermeasure", "params": {}, "summary": "deploy_cm"}
            if tick >= self.designate_hold_until_tick and hostile_id and (ship.policy.policy != "ENGAGE_AUTHORIZED" or ship.policy.target_id != hostile_id):
                return {"kind": "ops", "seat": "ops", "action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": hostile_id}, "summary": f"engage_{hostile_id}"}
            if hostile_id:
                tr_h = ship.tracks.get(hostile_id) or {}
                if (
                    tick >= self.designate_hold_until_tick
                    and (ship.fc_target_id != hostile_id or ship.fc_state in ("IDLE", "BROKEN"))
                    and not tr_h.get("bearing_only")
                ):
                    return {"kind": "ops", "seat": "ops", "action": "designate", "params": {"target_id": hostile_id}, "summary": f"lock_{hostile_id}"}
                if (tr_h.get("jammed") or tr_h.get("lock_quality") != "LOCKED") and ship.sensors.ping_cooldown_ticks == 0 and ship.sensors.ping_active_ticks == 0 and ship.systems.pd_capacitor_mj >= 2.0:
                    return {"kind": "ops", "seat": "ops", "action": "sensor_ping", "params": {}, "summary": "lidar_ping"}
                has_salvo_ammo = (
                    (ship.systems.ordnance_family in ("missile", "rocket") and ship.systems.ordnance_ammo > 0)
                    or ship.systems.torpedo_ammo > 0
                )
                salvo_cd_ok = (
                    (ship.systems.ordnance_family in ("missile", "rocket") and ship.policy.ordnance_cooldown_ticks == 0)
                    or (ship.systems.torpedo_ammo > 0 and ship.policy.torpedo_cooldown_ticks == 0)
                )
                if (
                    tick >= self.salvo_hold_until_tick
                    and has_salvo_ammo
                    and salvo_cd_ok
                    and not ship.salvo_queue
                    and hostile_dist <= salvo_range_m
                    and ship.systems.pd_capacitor_mj >= 2.5
                    and tick % 360 == 0
                ):
                    if ship.systems.ordnance_family == "rocket" and hostile_dist <= rocket_range_m:
                        return {"kind": "ops", "seat": "ops", "action": "launch_salvo", "params": {"target_id": hostile_id, "count": 2, "ordnance": "rocket", "require_lock": False}, "summary": f"rkt_salvo_{hostile_id}"}
                    if ship.fc_state == "LOCKED" and ship.fc_target_id == hostile_id:
                        return {"kind": "ops", "seat": "ops", "action": "launch_salvo", "params": {"target_id": hostile_id, "count": 2, "ordnance": "auto", "require_lock": True}, "summary": f"salvo_{hostile_id}"}
            if len(ship.salvos) > 0 and not ship.systems.jammer_enabled and ship.systems.reactor_cap >= 0.8:
                return {"kind": "ops", "seat": "ops", "action": "set_jammer", "params": {"enabled": True}, "summary": "jammer_on"}
            if not ship.salvos and ship.systems.jammer_enabled and tick % 180 == 0:
                return {"kind": "ops", "seat": "ops", "action": "set_jammer", "params": {"enabled": False}, "summary": "jammer_off"}
        else:
            if ship.pdc.mode != "INTERCEPT":
                return {"kind": "ops", "seat": "ops", "action": "set_pdc_mode", "params": {"mode": "INTERCEPT"}, "summary": "pdc_intercept"}
            if ship.sensors.mode != "ACTIVE" and (hostile_id and hostile_dist <= salvo_range_m):
                return {"kind": "ops", "seat": "ops", "action": "sensor_mode", "params": {"mode": "ACTIVE"}, "summary": "sensor_active"}
            if ship.policy.policy != "DEFEND_POINT":
                return {"kind": "ops", "seat": "ops", "action": "set_policy", "params": {"policy": "DEFEND_POINT", "target_id": hostile_id}, "summary": "policy_defend"}

        if incoming_close and ship.systems.cm_ammo > 0 and len(ship.salvos) > 0:
            return {"kind": "ops", "seat": "ops", "action": "launch_countermeasure", "params": {}, "summary": "deploy_cm"}
        return None

    def _plan_command(self, tick, ship, doc, hostile_id, hostile_dist):
        comp_sum = ship.compartments.snapshot_dict()
        in_danger = bool(ship.salvos) or comp_sum.get("fire_count", 0) > 0 or comp_sum.get("breach_count", 0) > 0 or (hostile_id is not None and hostile_dist <= 5000.0)
        want_alert = "RED" if in_danger else ("YELLOW" if hostile_id is not None else "GREEN")
        if ship.alert_condition != want_alert:
            return {"kind": "command", "seat": "command", "action": "battle_stations", "params": {"condition": want_alert}, "summary": f"alert_{want_alert.lower()}"}
        fire_deck, _, breach_deck = self._worst_deck_issue(ship)
        prio = fire_deck or breach_deck
        if prio != ship.dc_priority_deck:
            return {"kind": "command", "seat": "command", "action": "dc_priority", "params": {"deck": prio}, "summary": f"dcprio_{prio or 'none'}"}
        juice_thresh = float(self.tuning.get("command_juice_stress_threshold", 0.78))
        if ship.systems.crew_stress >= juice_thresh and ship.systems.stim_load < 0.55 and ship.systems.juice_doses > 0 and not ship.systems.juice_active():
            return {"kind": "engineering", "seat": "command", "action": "inject_juice", "params": {}, "summary": "inject_juice"}
        return None

    def _plan_helm(self, tick, ship, doc, hostile_id, hostile_dist=0.0):
        if ship.pilot.owner is not None or ship.docking.latched or ship.fleet_order != "MANUAL":
            return None
        close_m = float(self.tuning.get("helm_aggressive_close_m", 2800.0))
        if doc == "AGGRESSIVE" and hostile_id:
            want_mode = "GOTO_TARGET" if hostile_dist > close_m else "ALIGN_TARGET"
            if ship.assist.mode != want_mode or ship.assist.target_id != hostile_id:
                return {"kind": "helm_watch_assist", "seat": "helm", "mode": want_mode, "target_id": hostile_id, "summary": f"{want_mode.lower()}_{hostile_id}"}
        else:
            if norm(ship.motion.velocity) > 3.0 and ship.assist.mode != "KILL_VELOCITY":
                return {"kind": "helm_watch_assist", "seat": "helm", "mode": "KILL_VELOCITY", "target_id": None, "summary": "kill_velocity"}
            if norm(ship.motion.velocity) <= 3.0 and ship.assist.mode == "MANUAL":
                return {"kind": "helm_watch_assist", "seat": "helm", "mode": "HOLD_ATTITUDE", "target_id": None, "summary": "hold_attitude"}
        return None

    def snapshot_dict(self, seat_owners: dict) -> dict:
        out = {}
        for seat, entry in self.officers.items():
            human_held = seat_owners.get(seat) is not None
            out[seat] = {
                "enabled": bool(entry["enabled"]),
                "doctrine": str(entry["doctrine"]),
                "active": bool(entry["enabled"] and entry["active"] and not human_held),
                "last_action": str(entry["last_action"]),
            }
        return out

    def export_state(self) -> dict:
        out = {seat: dict(entry) for seat, entry in self.officers.items()}
        out["_meta"] = {
            "salvo_hold_until_tick": int(self.salvo_hold_until_tick),
            "designate_hold_until_tick": int(self.designate_hold_until_tick),
        }
        return out

    def restore_state(self, data: dict) -> None:
        if not isinstance(data, dict):
            return
        meta = data.get("_meta")
        if isinstance(meta, dict):
            self.salvo_hold_until_tick = int(meta.get("salvo_hold_until_tick", 0))
            self.designate_hold_until_tick = int(meta.get("designate_hold_until_tick", 0))
        for seat, saved in data.items():
            if seat in self.officers and isinstance(saved, dict):
                self.officers[seat]["enabled"] = bool(saved.get("enabled", False))
                doc = str(saved.get("doctrine", "CONSERVATIVE")).upper()
                if doc in VALID_WATCH_DOCTRINES:
                    self.officers[seat]["doctrine"] = doc
                self.officers[seat]["active"] = bool(saved.get("active", False))
                self.officers[seat]["last_action"] = str(saved.get("last_action", ""))
                self.officers[seat]["last_tick"] = int(saved.get("last_tick", 0))
