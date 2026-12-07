"""Authoritative fixed-step simulation for Sprints 2-5 (coupled systems, assist, crew, scenarios)."""
import math
import uuid

from .assist import FlightAssist
from .docking import Berth, DockingController
from .motion import ZERO, add, bounded, norm, normalize, scale, sub
from .policy import CommandPolicy
from .scenarios import load_scenario
from .sensors import SensorSuite
from .shipos import HELP_TEXT, format_status
from .stations import StationManager
from .systems import DriveBank, ShipSystems
from .wire import VERSION_V2

HZ = 60
DT = 1.0 / HZ


class Simulation:
    protocol_version = VERSION_V2

    def __init__(self, scenario_id="flight_lab_02", *, ceiling=1.0, seed=None,
                 epoch=None, solo_mode=True, join_token=None):
        self.manifest = load_scenario(scenario_id)
        self.fixture = self.manifest["scenario_id"]
        self.seed = int(self.manifest["seed"] if seed is None else seed)
        self.epoch = uuid.uuid4().hex if epoch is None else epoch
        self.ceiling = ceiling
        self.solo_mode = solo_mode
        self.tick = 0

        ship_cfg = self.manifest["ship"]
        from .motion import Motion
        self.motion = Motion(
            position=tuple(float(x) for x in ship_cfg["position_m"]),
            velocity=tuple(float(x) for x in ship_cfg["velocity_mps"]),
        )
        banks = {
            "a": DriveBank("a", ship_cfg.get("bank_a_status", "NOMINAL"), 0.5, float(ship_cfg.get("bank_a_heat_multiplier", 1.0))),
            "b": DriveBank("b", ship_cfg.get("bank_b_status", "NOMINAL"), 0.5, float(ship_cfg.get("bank_b_heat_multiplier", 1.0))),
        }
        bus_split = ship_cfg.get("bus_split")
        self.systems = ShipSystems(
            ceiling=ceiling,
            dry_mass_kg=float(ship_cfg.get("dry_mass_kg", 850.0)),
            main_fuel_kg=float(ship_cfg.get("main_fuel_kg", 120.0)),
            rcs_fuel_kg=float(ship_cfg.get("rcs_fuel_kg", 30.0)),
            banks=banks,
            **(dict(bus_split=dict(bus_split)) if bus_split else {}),
        )
        self.pilot = StationManager(
            self.epoch,
            enabled_seats=self.manifest["enabled_seats"],
            solo_mode=solo_mode,
            join_token=join_token,
        )
        self.assist = FlightAssist()
        berth_cfg = self.manifest.get("berth")
        berth = Berth(
            id=berth_cfg["id"],
            position_m=tuple(float(x) for x in berth_cfg["position_m"]),
            velocity_mps=tuple(float(x) for x in berth_cfg.get("velocity_mps", ZERO)),
            forward_world=tuple(float(x) for x in berth_cfg.get("forward_world", (-1.0, 0.0, 0.0))),
            up_world=tuple(float(x) for x in berth_cfg.get("up_world", (0.0, 0.0, 1.0))),
        ) if berth_cfg else None
        self.docking = DockingController(berth)
        self.sensors = SensorSuite(seed=self.seed)
        self.policy = CommandPolicy()

        self.contacts = [
            {
                "id": c["id"],
                "kind": c.get("kind", "beacon"),
                "position_m": [float(x) for x in c["position_m"]],
                "velocity_mps": [float(x) for x in c.get("velocity_mps", ZERO)],
                "emission": float(c.get("emission", 1.0)),
                "hostile": bool(c.get("hostile", False)),
                "hp": int(c.get("hp", 1)),
                "forward_world": c.get("forward_world"),
                "up_world": c.get("up_world"),
            }
            for c in self.manifest["contacts"]
        ]
        self.faults = [dict(f, triggered=False) for f in self.manifest.get("faults", ())]
        self.salvos = []
        self.salvo_seq = 0
        self.hostile_cooldown = 90
        self.tracks = self.sensors.update(0, self.motion.position, self.motion.velocity, self.systems, self.contacts)

        self.requested = 0.0
        self.available, _, _ = self.systems.available_limits(DT)
        self.delivered = 0.0
        self.rcs_requested = ZERO
        self.rcs_force = ZERO
        self.angular_rate = ZERO
        self.reasons = ["unowned"]
        self.alerts = []
        self.alert_seq = 0
        self.dwell_ticks = 0
        self.finished = False
        self.outcome = "IN_PROGRESS"
        self.debrief = None
        self.crew_changes = []

    @property
    def owner(self):
        return self.pilot.owner

    @property
    def last_refresh_tick(self):
        return self.pilot.last_refresh_tick

    def _add_alert(self, severity, code, text):
        if any(a["code"] == code and not a["acked"] for a in self.alerts):
            return
        self.alert_seq += 1
        self.alerts.append({
            "id": str(self.alert_seq),
            "tick": self.tick,
            "severity": severity,
            "code": code,
            "text": text,
            "acked": False,
        })
        if len(self.alerts) > 16:
            self.alerts.pop(0)

    def _primary_target_id(self):
        obj = self.manifest["objective"]
        if obj["type"] == "dock_or_abort":
            return obj["berth_id"]
        if obj["type"] == "encounter_survive_or_neutralize":
            return obj["safe_id"]
        return obj["target_id"]

    def _find_contact(self, cid):
        for c in self.contacts:
            if c["id"] == cid:
                return c
        return None

    def _step_environment(self, events):
        for c in self.contacts:
            for idx in range(3):
                c["position_m"][idx] += c["velocity_mps"][idx] * DT
        if self.docking.berth is not None:
            bc = self._find_contact(self.docking.berth.id)
            if bc:
                self.docking.berth.position_m = tuple(bc["position_m"])

        # Scheduled scenario faults
        for f in self.faults:
            if not f["triggered"] and self.tick >= f["tick"]:
                f["triggered"] = True
                kind = f["kind"]
                if kind == "thermal_spike":
                    self.systems.drive_temp_k += float(f.get("delta_k", 120.0))
                    self._add_alert("WARNING", "thermal_spike", "Drive thermal spike detected; trim burn or purge coolant")
                    events.append(self._event("thermal_spike"))
                elif kind == "hud_trip":
                    self.systems.hud_bus_online = False
                    self._add_alert("WARNING", "hud_trip", "HUD BUS TRIPPED; recover via ShipOS (~)")
                    events.append(self._event("hud_trip"))

        # Hostile entity behavior & salvo movement in encounter_01
        for c in self.contacts:
            if c.get("hostile") and c.get("hp", 0) > 0:
                dist_m = norm(sub(tuple(c["position_m"]), self.motion.position))
                if dist_m <= 2300.0:
                    if self.hostile_cooldown > 0:
                        self.hostile_cooldown -= 1
                    else:
                        self.hostile_cooldown = 240
                        self.salvo_seq += 1
                        vel = scale(normalize(sub(self.motion.position, tuple(c["position_m"]))), 110.0)
                        self.salvos.append({
                            "id": f"salvo_{self.salvo_seq}",
                            "position_m": list(c["position_m"]),
                            "velocity_mps": list(vel),
                            "active": True,
                        })
                        self._add_alert("WARNING", "incoming_salvo", f"Incoming salvo from {c['id']}")
                        events.append(self._event("incoming_salvo", extra={"salvo_id": f"salvo_{self.salvo_seq}"}))

        for s in self.salvos:
            if not s["active"]:
                continue
            for idx in range(3):
                s["position_m"][idx] += s["velocity_mps"][idx] * DT
            if norm(sub(tuple(s["position_m"]), self.motion.position)) <= 35.0:
                s["active"] = False
                self.sensors.health = max(0.45, self.sensors.health - 0.30)
                self.systems.hud_bus_online = False
                self._add_alert("CRITICAL", "salvo_impact", "Salvo impact: HUD bus tripped & sensors degraded")
                events.append(self._event("salvo_impact"))
        self.salvos = [s for s in self.salvos if s["active"]]

    def _event(self, reason, session=None, seat=None, extra=None):
        ev = {
            "v": VERSION_V2, "type": "event", "epoch": self.epoch,
            "session": session, "tick": self.tick, "revision": self.tick,
            "seq": self.pilot.last_applied_seq, "reason": reason,
        }
        if seat is not None:
            ev["seat"] = seat
        if extra:
            ev.update(extra)
        return ev

    def _refresh_tracks(self):
        self.tracks = self.sensors.update(
            self.tick, self.motion.position, self.motion.velocity, self.systems, self.contacts
        )

    def step(self, commands=(), disconnected=(), *, wall_expired=False, backlog=False):
        self.tick += 1
        env_events = []
        self._step_environment(env_events)
        self._refresh_tracks()

        acks, events, actions = self.pilot.resolve(
            self.tick, commands, disconnected,
            wall_expired=wall_expired, backlog=backlog,
            assist_active=(self.assist.mode != "MANUAL"),
            docked_latched=self.docking.latched,
        )
        events = env_events + events
        ack_lookup = {(a["session"], a["seq"]): a for a in acks}

        for act in actions:
            kind = act["kind"]
            if kind == "abort_assist":
                if self.assist.abort(act["reason"]):
                    events.append(self._event("assist_aborted", extra={"detail": act["reason"]}))
            elif kind == "manual_input_takeover":
                if self.assist.abort("manual_takeover"):
                    events.append(self._event("manual_takeover", session=self.pilot.owner, seat="helm"))
            elif kind == "assist":
                mode = act["mode"].upper()
                target_id = act["target_id"] or self._primary_target_id()
                ack = ack_lookup.get((act["session"], act["seq"]))
                if mode in ("GOTO_TARGET", "DOCK_ALIGN"):
                    tr = self.tracks.get(target_id)
                    if tr is None or tr.get("lost"):
                        if ack:
                            ack.update(status="denied", reason="target_lost")
                        continue
                try:
                    self.assist.engage(mode, target_id)
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                    continue
                events.append(self._event("assist_engaged", session=act["session"], seat="helm",
                                          extra={"assist_mode": self.assist.mode, "target_id": target_id}))
            elif kind == "engineering":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self._apply_engineering(act["action"], act["params"], act["session"])
                if err:
                    if ack:
                        ack.update(status="denied", reason=err)
                else:
                    events.append(self._event("engineering_change", session=act["session"], seat="engineering",
                                              extra={"action": act["action"]}))
            elif kind == "ops":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self._apply_ops(act["action"], act["params"], act["session"])
                if err:
                    if ack:
                        ack.update(status="denied", reason=err)
                else:
                    events.append(self._event("policy_change", session=act["session"], seat="ops",
                                              extra={"action": act["action"]}))
            elif kind == "dock_latch":
                ack = ack_lookup.get((act["session"], act["seq"]))
                ok, reason = self.docking.try_latch(self.motion)
                if not ok:
                    if ack:
                        ack.update(status="denied", reason=reason)
                else:
                    self.pilot.latch(self.tick, "docked_latched")
                    self.assist.abort("docked_latched")
                    events.append(self._event("docked_latched", session=act["session"], seat="helm"))
            elif kind == "undock":
                ack = ack_lookup.get((act["session"], act["seq"]))
                ok, reason = self.docking.undock()
                if not ok:
                    if ack:
                        ack.update(status="denied", reason=reason)
                else:
                    self.pilot.latch(self.tick, "cut")
                    events.append(self._event("undocked", session=act["session"], seat="helm"))
            elif kind == "alert_ack":
                tgt = act["target"]
                for a in self.alerts:
                    if tgt == "all" or a["id"] == tgt:
                        a["acked"] = True
            elif kind == "shipos_help":
                events.append(self._event("shipos_reply", session=act["session"],
                                          extra={"seq": act["seq"], "text": HELP_TEXT}))
            elif kind == "shipos_status":
                snap = self.snapshot()
                events.append(self._event("shipos_reply", session=act["session"],
                                          extra={"seq": act["seq"], "text": format_status(snap)}))
            elif kind == "shipos_alerts":
                lines = [f"[{a['id']}] {a['severity']} {a['code']}: {a['text']} ({'ACK' if a['acked'] else 'NEW'})" for a in self.alerts]
                events.append(self._event("shipos_reply", session=act["session"],
                                          extra={"seq": act["seq"], "text": "\n".join(lines) if lines else "No active alerts"}))

        # Compute ops policy + propulsion + integrate
        evade_rcs, pol_events, target_hits = self.policy.step(
            DT, self.motion, self.systems, self.sensors, self.tracks, self.salvos,
        )
        if self.policy.policy == "SILENT_COAST":
            self._refresh_tracks()
        for pe in pol_events:
            events.append(self._event(pe["reason"], extra=pe))
        for hit in target_hits:
            tc = self._find_contact(hit["target_id"])
            if tc and tc.get("hp", 0) > 0:
                tc["hp"] = max(0, tc["hp"] - int(hit["damage"]))
                if tc["hp"] == 0:
                    tc["hostile"] = False
                    tc["velocity_mps"] = [0.0, 0.0, 0.0]
                    self._add_alert("INFO", "target_neutralized", f"Contact {tc['id']} neutralized")
                    events.append(self._event("target_neutralized", extra={"target_id": tc["id"]}))

        drive_avail, rcs_avail, sys_reasons = self.systems.available_limits(DT)
        self.available = drive_avail

        if self.docking.latched:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            self.angular_rate = ZERO
            self.docking.hold_latched_pose(self.motion, DT)
            self.systems.step_after_forces(DT, 0.0, 0.0)
            reasons = ["docked_latched"]
        elif self.pilot.armed:
            if self.assist.mode != "MANUAL":
                target_state = self.tracks.get(self.assist.target_id) if self.assist.target_id else None
                req_throttle, req_trans, req_rate, assist_ev = self.assist.compute(
                    DT, self.motion, self.systems, target_state,
                    arrival_radius=float(self.manifest["objective"].get("radius_m", self.manifest["objective"].get("safe_radius_m", 25.0))),
                    arrival_speed=float(self.manifest["objective"].get("speed_mps", self.manifest["objective"].get("safe_speed_mps", 0.5))),
                )
                if assist_ev:
                    events.append(self._event("assist_fault", session=self.pilot.owner, seat="helm", extra={"detail": assist_ev}))
                    self._add_alert("WARNING", f"assist_{assist_ev}", f"Assist faulted: {assist_ev}")
                    if assist_ev in ("insufficient_fuel", "thermal_trip", "power_unavailable", "target_lost", "timeout"):
                        self.pilot.latch(self.tick, assist_ev)
            else:
                req_throttle = self.pilot.throttle
                req_trans = self.pilot.translation
                req_rate = self.pilot.rate

            combined_trans = bounded(add(req_trans, evade_rcs))
            self.requested = req_throttle
            self.rcs_requested = combined_trans
            self.delivered = min(req_throttle, drive_avail)
            rcs_demand = norm(combined_trans)
            rcs_actual = min(rcs_demand, rcs_avail)
            self.rcs_force = scale(combined_trans, self.systems.rcs_max_n * rcs_actual / rcs_demand) if rcs_demand else ZERO
            self.angular_rate = scale(req_rate, math.pi / 6.0)
            fx, fy, fz = self.rcs_force
            self.motion.advance(
                DT,
                (self.systems.main_max_n * self.delivered + fx, fy, fz),
                self.systems.mass_kg,
                self.angular_rate,
            )
            self.systems.step_after_forces(DT, self.delivered, rcs_actual)
            reasons = list(sys_reasons)
            if self.delivered < self.requested and "cap" not in reasons and "thermal_derate" not in reasons and "power_limited" not in reasons and "bank_limited" not in reasons and "drive_exhausted" not in reasons:
                reasons.append("cap")
        else:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            self.angular_rate = ZERO
            self.motion.advance(DT, ZERO, self.systems.mass_kg, ZERO)
            self.systems.step_after_forces(DT, 0.0, 0.0)
            reasons = [self.pilot.reason] if self.pilot.reason else []
            for r in sys_reasons:
                if r not in reasons:
                    reasons.append(r)

        impact_ev = self.docking.evaluate(self.motion)
        if impact_ev:
            self._add_alert("WARNING", impact_ev, "Collar approach speed exceeded safe capture limit")
            events.append(self._event(impact_ev, session=self.pilot.owner, seat="helm"))

        for r in reasons:
            if r not in self.reasons and r in ("drive_exhausted", "rcs_exhausted", "thermal_trip", "thermal_derate", "power_limited", "cap"):
                events.append(self._event(r, session=self.pilot.owner))
        self.reasons = reasons

        self._evaluate_objective(events)
        return acks, events

    def _apply_engineering(self, action, params, session):
        try:
            if action == "reactor_cap":
                self.systems.set_reactor_cap(params["fraction"])
            elif action == "bus_split":
                self.systems.set_bus_split(params)
            elif action == "radiator_mode":
                self.systems.set_radiator_mode(params["mode"])
            elif action == "bank_state":
                self.systems.set_bank_state(params["bank"], params["state"])
            elif action == "breaker":
                self.systems.set_breaker(params["target"], params["state"])
            elif action == "overdrive":
                self.systems.overdrive = bool(params["enabled"])
            else:
                return f"unknown_engineering_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        if action in ("breaker", "bus_split"):
            self._refresh_tracks()
        self.crew_changes.append({"tick": self.tick, "seat": "engineering", "session": session, "action": action})
        return None

    def _apply_ops(self, action, params, session):
        try:
            if action == "sensor_mode":
                self.sensors.set_mode(params["mode"])
                self._refresh_tracks()
            elif action == "set_policy":
                ok, status = self.policy.set_policy(
                    params["policy"], session, "ops",
                    target_id=params.get("target_id"), tracks=self.tracks,
                )
                if not ok:
                    return status
                if self.policy.policy == "SILENT_COAST" and self.sensors.mode != "PASSIVE":
                    self.sensors.set_mode("PASSIVE")
                    self._refresh_tracks()
            else:
                return f"unknown_ops_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        self.crew_changes.append({"tick": self.tick, "seat": "ops", "session": session, "action": action})
        return None

    def _evaluate_objective(self, events):
        if self.finished:
            return
        obj = self.manifest["objective"]
        otype = obj["type"]
        if otype in ("beacon_dwell", "rescue_hold"):
            c = self._find_contact(obj["target_id"])
            dist_m, speed_mps, _ = self.motion.relative(tuple(c["position_m"]), tuple(c["velocity_mps"]))
            if dist_m <= obj["radius_m"] and speed_mps < obj["speed_mps"]:
                self.dwell_ticks += 1
            else:
                self.dwell_ticks = 0
            if self.dwell_ticks >= obj["dwell_ticks"]:
                self.finished = True
                self.outcome = "RESCUED" if otype == "rescue_hold" else "COMPLETE"
            elif otype == "rescue_hold" and self.tick * DT > float(obj["deadline_s"]):
                self.finished = True
                self.outcome = "FAILED_DEADLINE"
        elif otype == "dock_or_abort":
            if self.docking.latched:
                self.finished = True
                self.outcome = "DOCKED"
            else:
                ab = self._find_contact(obj["abort_id"])
                dist_m, speed_mps, _ = self.motion.relative(tuple(ab["position_m"]), tuple(ab["velocity_mps"]))
                if dist_m <= obj["abort_radius_m"] and speed_mps < obj["abort_speed_mps"]:
                    self.dwell_ticks += 1
                else:
                    self.dwell_ticks = 0
                if self.dwell_ticks >= obj["dwell_ticks"]:
                    self.finished = True
                    self.outcome = "ABORTED_SAFE"
        elif otype == "encounter_survive_or_neutralize":
            hostile = self._find_contact(obj["hostile_id"])
            safe = self._find_contact(obj["safe_id"])
            dist_m, speed_mps, _ = self.motion.relative(tuple(safe["position_m"]), tuple(safe["velocity_mps"]))
            if dist_m <= obj["safe_radius_m"] and speed_mps < obj["safe_speed_mps"]:
                self.dwell_ticks += 1
            else:
                self.dwell_ticks = 0
            if hostile.get("hp", 0) == 0 or self.dwell_ticks >= obj["dwell_ticks"]:
                self.finished = True
                self.outcome = "VICTORY"

        if self.finished:
            self.debrief = {
                "outcome": self.outcome,
                "finish_tick": self.tick,
                "sim_time_s": self.tick * DT,
                "main_fuel_remaining_kg": round(self.systems.main_fuel_kg, 2),
                "rcs_fuel_remaining_kg": round(self.systems.rcs_fuel_kg, 2),
                "drive_temp_k": round(self.systems.drive_temp_k, 1),
                "crew_changes": list(self.crew_changes[-16:]),
            }
            events.append(self._event("finished", session=self.pilot.owner, extra={"outcome": self.outcome}))

    def snapshot(self):
        primary_id = self._primary_target_id()
        c = self._find_contact(primary_id)
        t_pos = tuple(c["position_m"]) if c else ZERO
        t_vel = tuple(c["velocity_mps"]) if c else ZERO
        distance, speed, closing = self.motion.relative(t_pos, t_vel)
        p = self.pilot
        snap = {
            "v": VERSION_V2,
            "type": "snapshot",
            "epoch": self.epoch,
            "tick": self.tick,
            "revision": self.tick,
            "sim_time_s": self.tick * DT,
            "fixture": self.fixture,
            "seed": self.seed,
            "ship_id": "lab_ship",
            "position_m": list(self.motion.position),
            "velocity_mps": list(self.motion.velocity),
            "q": list(self.motion.q),
            "rate_rad_s": list(self.angular_rate),
            "beacon_id": primary_id,
            "beacon_position_m": list(t_pos),
            "beacon_velocity_mps": list(t_vel),
            "mode": "assist" if self.assist.mode != "MANUAL" else "manual",
            "owner": p.owner,
            "seat_owners": dict(p.seats),
            "enabled_seats": list(p.enabled_seats),
            "solo_mode": p.solo_mode,
            "armed": p.armed,
            "neutral_ready": p.neutral_tick is not None,
            "last_applied_seq": p.last_applied_seq,
            "requested": self.requested,
            "available": self.available,
            "delivered": self.delivered,
            "delivered_n": self.delivered * self.systems.main_max_n,
            "rcs_requested": list(self.rcs_requested),
            "rcs_delivered_n": list(self.rcs_force),
            "drive_s": self.systems.drive_s_equiv,
            "rcs_s": self.systems.rcs_s_equiv,
            "reasons": list(self.reasons),
            "range_m": distance,
            "closing_mps": closing,
            "speed_mps": speed,
            "dwell_ticks": self.dwell_ticks,
            "finished": self.finished,
            "outcome": self.outcome,
            "debrief": self.debrief,
            "alerts": list(self.alerts),
            "sensor_mode": self.sensors.mode,
            "sensor_health": self.sensors.health,
            "tracks": self.tracks,
            "salvos": [list(s["position_m"]) for s in self.salvos if s["active"]],
        }
        snap.update(self.systems.snapshot_dict())
        snap.update(self.assist.snapshot_dict())
        snap.update(self.docking.snapshot_dict())
        snap.update(self.policy.snapshot_dict())
        return snap
