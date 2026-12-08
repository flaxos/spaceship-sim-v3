"""Authoritative fixed-step simulation for Sprints 2-8 (systems, assist, crew, Expanse flight, hulls, Belt Sector)."""
import json
import math
from pathlib import Path
import uuid

from .assist import FlightAssist
from .docking import Berth, DockingController
from .gravity import GravitySource, gravity_accel
from .hulls import load_hull, validate_scenario_capabilities
from .motion import ZERO, add, bounded, clamp, dot, norm, normalize, rotate, rotate_inv, scale, sub
from .policy import CommandPolicy, forward_boresight
from .scenarios import load_scenario
from .sector import SectorController
from .sensors import SensorSuite
from .shipos import HELP_TEXT, build_draft_plan, format_status
from .standby import EngineeringStandby
from .stations import StationManager
from .subsystems import SubsystemSet
from .systems import DriveBank, ShipSystems
from .tether import TetherController
from .wire import VERSION_V2

HZ = 60
DT = 1.0 / HZ


class Simulation:
    protocol_version = VERSION_V2

    def __init__(self, scenario_id="flight_lab_02", *, ceiling=1.0, seed=None,
                 epoch=None, solo_mode=True, join_token=None, hull_id=None, sector_save_path=None):
        self.manifest = load_scenario(scenario_id)
        self.fixture = self.manifest["scenario_id"]
        self.seed = int(self.manifest["seed"] if seed is None else seed)
        self.epoch = uuid.uuid4().hex if epoch is None else epoch
        self.ceiling = ceiling
        self.solo_mode = solo_mode
        self.sector_save_path = sector_save_path
        self.tick = 0

        ship_cfg = self.manifest["ship"]
        chosen_hull = hull_id or ship_cfg.get("hull_id")
        hull = None
        if chosen_hull and chosen_hull != "lab_ship":
            hull = load_hull(chosen_hull)
            validate_scenario_capabilities(hull, self.manifest)

        from .motion import Motion
        def _h(key, default):
            if hull is not None and key in hull:
                return hull[key]
            if key in ship_cfg:
                return ship_cfg[key]
            return default

        inertia_diag = tuple(float(x) for x in _h("inertia_diag", hull["inertia_diag_kg_m2"] if hull else (420.0, 950.0, 950.0)))
        self.motion = Motion(
            position=tuple(float(x) for x in ship_cfg["position_m"]),
            velocity=tuple(float(x) for x in ship_cfg["velocity_mps"]),
            inertia_diag=inertia_diag,
        )
        hbanks = hull["banks"] if hull else {}
        banks = {
            "a": DriveBank("a", ship_cfg.get("bank_a_status", "NOMINAL"),
                           float(hbanks.get("a", {}).get("rated_fraction", 0.5)),
                           float(ship_cfg.get("bank_a_heat_multiplier", hbanks.get("a", {}).get("heat_multiplier", 1.0)))),
            "b": DriveBank("b", ship_cfg.get("bank_b_status", "NOMINAL"),
                           float(hbanks.get("b", {}).get("rated_fraction", 0.5)),
                           float(ship_cfg.get("bank_b_heat_multiplier", hbanks.get("b", {}).get("heat_multiplier", 1.0)))),
        }
        bus_split = ship_cfg.get("bus_split")
        main_cap = float(hull["main_fuel_cap_kg"]) if hull else float(ship_cfg.get("main_fuel_kg", 120.0))
        rcs_cap = float(hull["rcs_fuel_cap_kg"]) if hull else float(ship_cfg.get("rcs_fuel_kg", 30.0))
        default_main = float(hull["main_fuel_cap_kg"]) if hull else 120.0
        default_rcs = float(hull["rcs_fuel_cap_kg"]) if hull else 30.0
        pd_cap = int(hull["hardpoints"].get("pd_turrets", 1) * 24) if hull else 24
        cm_cap = int(hull["hardpoints"].get("cm_racks", 8)) if hull else 8
        rg_cap = int(hull.get("railgun_ammo_cap", 12)) if hull else int(ship_cfg.get("railgun_ammo", 12))
        self.systems = ShipSystems(
            ceiling=ceiling,
            dry_mass_kg=float(_h("dry_mass_kg", 850.0)),
            main_fuel_kg=min(main_cap, float(ship_cfg.get("main_fuel_kg", default_main))),
            rcs_fuel_kg=min(rcs_cap, float(ship_cfg.get("rcs_fuel_kg", default_rcs))),
            main_fuel_cap_kg=main_cap,
            rcs_fuel_cap_kg=rcs_cap,
            main_max_n=float(_h("main_max_n", 1000.0)),
            rcs_max_n=float(_h("rcs_max_n", 100.0)),
            main_ve=float(_h("main_ve", 1000.0)),
            rcs_ve=float(_h("rcs_ve", 200.0)),
            physics_model=str(ship_cfg.get("physics_model", "expanse_v1" if hull else "kinematic")),
            rcs_torque_nm=float(_h("rcs_torque_nm", 240.0)),
            max_safe_g=float(_h("max_safe_g", 1.5)),
            reactor_max_mw=float(_h("reactor_max_mw", 10.0)),
            heatsink_max_k=float(_h("heatsink_max_k", 480.0)),
            radiator_area_m2=float(hull["radiator_area_m2"]) if hull else 18.0,
            pd_ammo=pd_cap if hull else 24,
            pd_ammo_cap=pd_cap,
            cm_ammo=cm_cap if hull else 8,
            cm_ammo_cap=cm_cap,
            railgun_ammo=int(ship_cfg.get("railgun_ammo", rg_cap)),
            railgun_ammo_cap=rg_cap,
            railgun_recoil_ns=float(ship_cfg.get("railgun_recoil_ns", 180.0)),
            hull_id=hull["hull_id"] if hull else "lab_ship",
            role_class=hull["role_class"] if hull else "courier",
            hardpoints=dict(hull["hardpoints"]) if hull else {"pd_turrets": 1, "railguns": 1, "cm_racks": 8, "tether_winch": 1},
            banks=banks,
            **(dict(bus_split=dict(bus_split)) if bus_split else {}),
        )
        self.gravity_sources = [GravitySource.from_dict(g) for g in self.manifest.get("gravity_sources", ())]
        self.sector = SectorController(self.manifest)
        self.subsystems = SubsystemSet(seed=self.seed, initial=ship_cfg.get("subsystems"))
        self.tether = TetherController()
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
        self.eng_standby = EngineeringStandby()
        self.chat_log = []
        self.chat_seq = 0
        self.draft_seq = 0
        self.draft_plans = {}
        self.last_draft = None

        self.contacts = []
        for idx, c in enumerate(self.manifest["contacts"]):
            item = {
                "id": c["id"],
                "kind": c.get("kind", "beacon"),
                "position_m": [float(x) for x in c["position_m"]],
                "velocity_mps": [float(x) for x in c.get("velocity_mps", ZERO)],
                "mass_kg": float(c.get("mass_kg", 900.0)),
                "emission": float(c.get("emission", 1.0)),
                "hostile": bool(c.get("hostile", False)),
                "forward_world": c.get("forward_world"),
                "up_world": c.get("up_world"),
            }
            if c.get("hostile") or "subsystems" in c:
                item["subsystems"] = SubsystemSet(seed=self.seed + idx, initial=c.get("subsystems"))
            self.contacts.append(item)
        self.faults = [dict(f, triggered=False) for f in self.manifest.get("faults", ())]
        self.salvos = []
        self.salvo_seq = 0
        self.projectiles = []
        self.proj_seq = 0
        self.countermeasures = []
        self.cm_seq = 0
        self.player_hit_seq = 0
        self.npc_hit_seq = 0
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
        if obj["type"] == "sector_sandbox":
            return self.docking.berth.id if self.docking.berth else obj["berth_id"]
        return obj["target_id"]

    def _find_contact(self, cid):
        for c in self.contacts:
            if c["id"] == cid:
                return c
        return None

    def _resolve_target_id(self, mode, target_id):
        if target_id:
            return target_id
        if mode == "ALIGN_TARGET":
            if self.policy.target_id:
                return self.policy.target_id
            for cid, tr in self.tracks.items():
                if tr.get("hostile") and not tr.get("lost"):
                    return cid
        return self._primary_target_id()

    def _fire_forward_railgun(self, session, seat, events):
        """Launch a ballistic spinal slug strictly along fixed hull +X nose (0 deg gimbal)."""
        if self.docking.latched:
            return "docked_latched"
        if self.systems.hardpoints.get("railguns", 1) < 1 and self.systems.railgun_ammo_cap == 0:
            return "no_railgun"
        if self.subsystems.node("pd_turret").status == "DESTROYED":
            return "weapon_destroyed"
        if self.systems.railgun_ammo <= 0:
            return "out_of_ammo"
        if self.systems.pd_capacitor_mj < 2.5:
            return "capacitor_low"
        if self.policy.engage_cooldown_ticks > 0:
            return "weapon_cycling"
        self.systems.railgun_ammo -= 1
        self.systems.pd_capacitor_mj -= 2.5
        self.policy.engage_cooldown_ticks = 35
        self.policy.shots_fired += 1
        self.proj_seq += 1
        fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
        vel = add(self.motion.velocity, scale(fwd, 6000.0))
        self.projectiles.append({
            "id": f"slug_{self.proj_seq}",
            "position_m": list(self.motion.position),
            "velocity_mps": list(vel),
            "ttl": 90,
            "damage": 0.65,
            "active": True,
        })
        dv = -self.systems.railgun_recoil_ns / max(1.0, self.systems.mass_kg)
        self.motion.velocity = add(self.motion.velocity, scale(fwd, dv))
        events.append(self._event("railgun_fired", session=session, seat=seat, extra={"slug_id": f"slug_{self.proj_seq}"}))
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

        # Advance active countermeasure decoys
        for cm in self.countermeasures:
            if not cm["active"]:
                continue
            for idx in range(3):
                cm["position_m"][idx] += cm["velocity_mps"][idx] * DT
            cm["ttl"] -= 1
            if cm["ttl"] <= 0:
                cm["active"] = False
        self.countermeasures = [cm for cm in self.countermeasures if cm["active"]]

        # Hostile entity behavior & salvo movement in encounter_01
        ir_detect_m = self.sensors.own_ir_detect_range_m(self.systems, self.delivered)
        for c in self.contacts:
            subs = c.get("subsystems")
            alive = bool(c.get("hostile")) and not (subs and subs.mission_kill())
            if alive:
                dist_m = norm(sub(tuple(c["position_m"]), self.motion.position))
                if dist_m <= min(2300.0, ir_detect_m):
                    if self.hostile_cooldown > 0:
                        self.hostile_cooldown -= 1
                    else:
                        pd_ok = not subs or subs.node("pd_turret").status != "DESTROYED"
                        self.hostile_cooldown = 240 if (not subs or subs.node("reactor").status == "NOMINAL") else 360
                        if pd_ok:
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
                self.player_hit_seq += 1
                hit_key, hit_node = self.subsystems.apply_hit(self.player_hit_seq, damage=0.45, targeted=False)
                if hit_key == "sensors":
                    self.sensors.health = max(0.35, self.sensors.health - 0.35)
                elif hit_key == "radiators":
                    self.systems.radiator_health = max(0.35, self.systems.radiator_health - 0.35)
                elif hit_key == "pd_turret":
                    self.systems.pd_capacitor_mj = max(0.0, self.systems.pd_capacitor_mj - 4.0)
                elif hit_key == "drive_b":
                    self.systems.banks["b"].status = "DEGRADED" if hit_node["health"] >= 0.35 else "TRIPPED"
                elif hit_key == "rcs_quad":
                    self.systems.rcs_health = max(0.45, self.systems.rcs_health - 0.30)
                elif hit_key == "reactor":
                    self.systems.reactor_health = max(0.55, self.systems.reactor_health - 0.25)
                    self.systems.hud_bus_online = False
                detail = f"Salvo hit {hit_key.upper()} ({hit_node['status']})" if hit_key else "Salvo impact"
                self._add_alert("CRITICAL", "salvo_impact", detail)
                events.append(self._event("salvo_impact", extra={"subsystem": hit_key}))
        self.salvos = [s for s in self.salvos if s["active"]]

        # Advance unguided ballistic forward railgun slugs along their fixed launch ray
        for p in self.projectiles:
            if not p["active"]:
                continue
            prev_pos = tuple(p["position_m"])
            new_pos = tuple(prev_pos[i] + p["velocity_mps"][i] * DT for i in range(3))
            p["position_m"] = list(new_pos)
            p["ttl"] -= 1
            seg = sub(new_pos, prev_pos)
            seg_sq = dot(seg, seg)
            for c in self.contacts:
                subs = c.get("subsystems")
                if not (c.get("hostile") and subs and not subs.mission_kill()):
                    continue
                c_pos = tuple(c["position_m"])
                t = clamp(dot(sub(c_pos, prev_pos), seg) / max(1e-9, seg_sq), 0.0, 1.0)
                closest = add(prev_pos, scale(seg, t))
                if norm(sub(c_pos, closest)) <= 55.0:
                    p["active"] = False
                    hit_key, hit_node = subs.apply_hit(self.npc_hit_seq + 1, damage=p["damage"], targeted=True)
                    self.npc_hit_seq += 1
                    events.append(self._event("target_subsystem_hit", extra={
                        "target_id": c["id"], "subsystem": hit_key, "status": hit_node["status"],
                    }))
                    if subs.node("drive_a").status in ("OFFLINE", "DESTROYED") or subs.node("drive_b").status in ("OFFLINE", "DESTROYED"):
                        c["velocity_mps"] = [v * 0.5 for v in c["velocity_mps"]]
                    if subs.mission_kill():
                        c["hostile"] = False
                        c["velocity_mps"] = [0.0, 0.0, 0.0]
                        self._add_alert("INFO", "target_neutralized", f"Contact {c['id']} mission-killed ({hit_key} {hit_node['status']})")
                        events.append(self._event("target_neutralized", extra={"target_id": c["id"], "subsystem": hit_key}))
                    break
            if p["ttl"] <= 0:
                p["active"] = False
        self.projectiles = [p for p in self.projectiles if p["active"]]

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
            cruise_rate=self.sector.cruise_rate,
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
                target_id = self._resolve_target_id(mode, act["target_id"])
                ack = ack_lookup.get((act["session"], act["seq"]))
                if mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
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
            elif kind == "fire":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self._fire_forward_railgun(act["session"], "helm", events)
                if err and ack:
                    ack.update(status="denied", reason=err)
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
                err = self._apply_ops(act["action"], act["params"], act["session"], events)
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
            elif kind == "sas":
                self.systems.sas_enabled = bool(act["enabled"])
                events.append(self._event("sas_changed", session=act["session"], seat="helm",
                                          extra={"sas_enabled": self.systems.sas_enabled}))
            elif kind == "tether":
                ack = ack_lookup.get((act["session"], act["seq"]))
                if act["action"] == "attach":
                    if self.systems.hardpoints.get("tether_winch", 1) < 1:
                        ok, reason = False, "no_tether_winch"
                    else:
                        tid = act.get("target_id") or self._primary_target_id()
                        ok, reason = self.tether.try_attach(self.motion, self._find_contact(tid))
                else:
                    ok, reason = self.tether.detach()
                if not ok:
                    if ack:
                        ack.update(status="denied", reason=reason)
                else:
                    events.append(self._event(reason, session=act["session"], seat="helm",
                                              extra={"target_id": self.tether.target_id}))
            elif kind == "cruise_skip":
                ack = ack_lookup.get((act["session"], act["seq"]))
                has_input = (self.pilot.throttle > 0.0 or any(self.pilot.translation) or any(self.pilot.rate))
                try:
                    res = self.sector.set_cruise_rate(
                        act["rate"], self.systems, self.assist, self.docking,
                        self.salvos, self.tracks, has_input,
                    )
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    rate_val, deny_reason = res if isinstance(res, tuple) else (res, None)
                    if deny_reason:
                        if ack:
                            ack.update(status="denied", reason=deny_reason)
                    else:
                        events.append(self._event("cruise_changed", session=act["session"], seat="helm",
                                                  extra={"cruise_rate": rate_val}))
            elif kind == "service":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    svc = self.sector.start_service(act["action"], self.docking)
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    events.append(self._event("service_started", session=act["session"], seat=act["seat"],
                                              extra={"service": svc["kind"]}))
            elif kind == "select_berth":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    bid = self.sector.select_berth(act["berth_id"], self.contacts, self.docking)
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    events.append(self._event("berth_selected", session=act["session"], seat="helm",
                                              extra={"berth_id": bid}))
            elif kind == "contract":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    c = self.sector.accept_contract(act["contract_id"], self.tick)
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    events.append(self._event("contract_accepted", session=act["session"], seat="helm",
                                              extra={"contract_id": c["id"]}))
            elif kind == "sector_save":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    ckpt = self.export_checkpoint()
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    if self.sector_save_path:
                        Path(self.sector_save_path).write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
                    events.append(self._event("sector_saved", session=act["session"], extra={"tick": self.tick}))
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
            elif kind == "eng_claimed":
                yielded = self.eng_standby.yield_on_human_claim()
                if yielded:
                    self._add_alert("INFO", "eng_standby_yielded", f"Standby {yielded} yielded to Engineering")
                    events.append(self._event("eng_standby_yielded", session=act["session"], seat="engineering",
                                              extra={"previous": yielded}))
            elif kind == "eng_policy":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    pol = self.eng_standby.set_policy(act["policy"], act["seat"])
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    events.append(self._event("eng_policy_changed", session=act["session"], seat=act["seat"],
                                              extra={"eng_policy": pol}))
            elif kind == "chat":
                self.chat_seq += 1
                entry = {"id": self.chat_seq, "tick": self.tick, "session": act["session"],
                         "seat": act["seat"], "text": act["text"]}
                self.chat_log.append(entry)
                if len(self.chat_log) > 24:
                    self.chat_log.pop(0)
                events.append(self._event("chat", session=act["session"], seat=act["seat"],
                                          extra={"text": act["text"]}))
            elif kind == "phrase_draft":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    draft = build_draft_plan(
                        self.draft_seq + 1, act["line"], self.pilot.held_seats(act["session"]), self.systems,
                    )
                except ValueError as err:
                    if ack:
                        ack.update(status="denied", reason=str(err))
                else:
                    self.draft_seq += 1
                    self.draft_plans[act["session"]] = draft
                    self.last_draft = draft
                    req_str = ", ".join(draft["required_seats"]) if draft["required_seats"] else "none"
                    blk = f" | MISSING SEATS: {', '.join(draft['blocked_seats'])}" if draft["blocked_seats"] else ""
                    reply_txt = (
                        f"DRAFT #{draft['draft_id']}: {draft['summary']}\n"
                        f"SEATS [{req_str}] | {draft['impact']}{blk}\n"
                        "Confirm with [ENTER] / `confirm` or cancel with [ESC] / `cancel`"
                    )
                    events.append(self._event("shipos_reply", session=act["session"],
                                              extra={"seq": act["seq"], "text": reply_txt, "draft_id": draft["draft_id"]}))
            elif kind == "phrase_confirm":
                ack = ack_lookup.get((act["session"], act["seq"]))
                sess = act["session"]
                draft = self.draft_plans.get(sess)
                want_id = act.get("draft_id")
                if draft is None or (want_id is not None and draft["draft_id"] != want_id):
                    if ack:
                        ack.update(status="denied", reason="no_active_draft")
                elif not act["accept"]:
                    self.draft_plans.pop(sess, None)
                    if self.last_draft and self.last_draft["draft_id"] == draft["draft_id"]:
                        self.last_draft = None
                    events.append(self._event("shipos_reply", session=sess,
                                              extra={"seq": act["seq"], "text": f"DRAFT #{draft['draft_id']} cancelled"}))
                else:
                    err = self._execute_draft(sess, draft, events)
                    if err:
                        if ack:
                            ack.update(status="denied", reason=err)
                    else:
                        self.draft_plans.pop(sess, None)
                        if self.last_draft and self.last_draft["draft_id"] == draft["draft_id"]:
                            self.last_draft = None
                        events.append(self._event("shipos_reply", session=sess,
                                                  extra={"seq": act["seq"], "text": f"EXECUTED #{draft['draft_id']}: {draft['summary']}"}))

        for s in disconnected:
            self.draft_plans.pop(s, None)

        alerts_before = len(self.alerts) + sum(1 for e in events if e["reason"] in ("incoming_salvo", "thermal_spike", "heat_soak_warning", "tether_snapped"))
        done_svc = self.sector.step_service(DT, self.docking, self.systems, self.subsystems, self.sensors)
        if done_svc:
            events.append(self._event("service_completed", extra={"service": done_svc}))

        # Compute engineering standby + ops policy + tether + propulsion + integrate
        for sev, code, txt in self.eng_standby.step(self.tick, self.systems, self.policy.policy):
            self._add_alert(sev, code, txt)
            events.append(self._event(code, extra={"detail": txt}))
        if self.eng_standby.policy != "MANUAL":
            self._refresh_tracks()
        _, _, _, bore_aligned = forward_boresight(self.motion, self.tracks, self.policy.target_id)
        evade_rcs, pol_events, target_hits = self.policy.step(
            DT, self.motion, self.systems, self.sensors, self.tracks, self.salvos, self.countermeasures,
            bore_aligned=bore_aligned,
        )
        if self.policy.policy == "SILENT_COAST":
            if self.systems.physics_model == "expanse_v1" and self.systems.radiator_deployed:
                self.systems.set_radiator_deploy(False)
            self._refresh_tracks()
        for pe in pol_events:
            events.append(self._event(pe["reason"], extra=pe))
        for hit in target_hits:
            if hit.get("action") == "fire_forward":
                self._fire_forward_railgun(self.policy.authorizer, "ops", events)

        tether_tc = self._find_contact(self.tether.target_id) if self.tether.target_id else None
        tether_force_world, tether_ev = self.tether.step(DT, self.motion, tether_tc)
        if tether_ev:
            self._add_alert("WARNING", tether_ev, "Tow tether tension limit exceeded — cable snapped!")
            events.append(self._event(tether_ev, session=self.pilot.owner, seat="helm"))

        drive_avail, rcs_avail, sys_reasons = self.systems.available_limits(DT)
        self.available = drive_avail

        if self.docking.latched:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            self.angular_rate = ZERO
            self.docking.hold_latched_pose(self.motion, DT)
            self.systems.step_after_forces(DT, 0.0, 0.0, accel_g=0.0)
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
            fx, fy, fz = self.rcs_force
            body_prop = (self.systems.main_max_n * self.delivered + fx, fy, fz)
            prop_world = add(rotate(self.motion.q, body_prop), tether_force_world)
            accel_g = norm(prop_world) / (max(1.0, self.systems.mass_kg) * 9.80665)

            if self.systems.physics_model == "expanse_v1":
                if self.assist.mode != "MANUAL":
                    rot_torque_cmd = req_rate
                elif self.systems.sas_enabled:
                    if req_rate == ZERO and norm(self.motion.omega_body) < 1e-4:
                        rot_torque_cmd = ZERO
                    else:
                        w_target = scale(req_rate, math.pi / 6.0)
                        t_scale = max(1.0, self.systems.rcs_torque_nm)
                        rot_torque_cmd = bounded(tuple(
                            self.motion.inertia_diag[i] * (w_target[i] - self.motion.omega_body[i]) * 4.5 / t_scale
                            for i in range(3)
                        ))
                else:
                    rot_torque_cmd = req_rate
                rot_demand = norm(rot_torque_cmd)
                rot_actual = min(rot_demand, rcs_avail)
                body_torque = scale(rot_torque_cmd, self.systems.rcs_torque_nm * rot_actual / rot_demand) if rot_demand > 1e-9 else ZERO
                accel_fn = (lambda pos: gravity_accel(pos, self.gravity_sources)) if self.gravity_sources else None
                self.motion.advance_verlet(DT, prop_world, self.systems.mass_kg, body_torque, accel_fn=accel_fn)
                self.angular_rate = self.motion.omega_body
                self.systems.step_after_forces(DT, self.delivered, rcs_actual, rcs_rot_norm=rot_actual, accel_g=accel_g)
            else:
                self.angular_rate = scale(req_rate, math.pi / 6.0)
                total_body = add(body_prop, rotate_inv(self.motion.q, tether_force_world)) if tether_force_world != ZERO else body_prop
                self.motion.advance(DT, total_body, self.systems.mass_kg, self.angular_rate)
                self.systems.step_after_forces(DT, self.delivered, rcs_actual, accel_g=accel_g)

            reasons = list(sys_reasons)
            if self.delivered < self.requested and "cap" not in reasons and "thermal_derate" not in reasons and "power_limited" not in reasons and "bank_limited" not in reasons and "drive_exhausted" not in reasons:
                reasons.append("cap")
        else:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            accel_g = norm(tether_force_world) / (max(1.0, self.systems.mass_kg) * 9.80665)
            if self.systems.physics_model == "expanse_v1":
                accel_fn = (lambda pos: gravity_accel(pos, self.gravity_sources)) if self.gravity_sources else None
                self.motion.advance_verlet(DT, tether_force_world, self.systems.mass_kg, ZERO, accel_fn=accel_fn)
                self.angular_rate = self.motion.omega_body
            else:
                self.angular_rate = ZERO
                body_tether = rotate_inv(self.motion.q, tether_force_world) if tether_force_world != ZERO else ZERO
                self.motion.advance(DT, body_tether, self.systems.mass_kg, ZERO)
            self.systems.step_after_forces(DT, 0.0, 0.0, accel_g=accel_g)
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

        contract_res = self.sector.evaluate_contracts(self.tick, DT, self.docking, self.tether, self.contacts, self.motion)
        if contract_res:
            ev_name, cid = contract_res
            events.append(self._event(ev_name, session=self.pilot.owner, extra={"contract_id": cid}))

        new_alerts = (
            (len(self.alerts) > alerts_before)
            or any(e["reason"] in ("incoming_salvo", "thermal_spike", "heat_soak_warning", "tether_snapped", "expired", "cut", "disconnect", "backlog", "manual_takeover") for e in events)
        )
        has_input = (self.pilot.throttle > 0.0 or any(self.pilot.translation) or any(self.pilot.rate))
        drop_reason = self.sector.maybe_drop_cruise(
            self.systems, self.assist, self.docking, self.salvos, self.tracks, has_input, new_alerts=new_alerts,
        )
        if drop_reason:
            events.append(self._event("cruise_changed", extra={"cruise_rate": 1, "detail": drop_reason}))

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
            elif action == "radiator_deploy":
                self.systems.set_radiator_deploy(params["deployed"])
            elif action == "bank_state":
                self.systems.set_bank_state(params["bank"], params["state"])
            elif action == "breaker":
                self.systems.set_breaker(params["target"], params["state"])
            elif action == "overdrive":
                self.systems.overdrive = bool(params["enabled"])
            elif action == "eng_policy":
                self.eng_standby.set_policy(params["policy"], "engineering")
            else:
                return f"unknown_engineering_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        if action in ("breaker", "bus_split"):
            self._refresh_tracks()
        self.crew_changes.append({"tick": self.tick, "seat": "engineering", "session": session, "action": action})
        return None

    def _execute_draft(self, session, draft, events):
        """Authorize every action in a confirmed draft atomically, then apply cleanly."""
        held = self.pilot.held_seats(session)
        # Pre-check permissions before applying partial state changes
        for item in draft["actions"]:
            kind = item["kind"]
            req = item.get("required_seat")
            if kind == "eng_policy":
                if not self.pilot.can_set_eng_policy(session):
                    return "wrong_seat" if held else "unowned"
                continue
            if req:
                eff = self.pilot._effective_seat(req)
                if self.pilot.seats.get(eff) != session:
                    return "wrong_seat" if held else "unowned"
            if kind == "assist":
                if self.docking.latched:
                    return "docked_latched"
                if not self.pilot.armed:
                    return "cut"
                mode = item["params"]["mode"].upper()
                tid = self._resolve_target_id(mode, item["params"].get("target_id"))
                if mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
                    tr = self.tracks.get(tid)
                    if tr is None or tr.get("lost"):
                        return "target_lost"
            elif kind == "fire":
                if self.docking.latched:
                    return "docked_latched"
            elif kind == "service":
                if not self.pilot.can_set_eng_policy(session):
                    return "wrong_seat" if held else "unowned"
                if not self.docking.latched:
                    return "not_docked"
            elif kind == "dock_latch":
                if not self.docking.last_metrics["corridor_ok"]:
                    return "outside_dock_corridor"

        # Apply validated steps
        for item in draft["actions"]:
            kind = item["kind"]
            params = item["params"]
            if kind == "engineering":
                err = self._apply_engineering(item["action"], params, session)
                if err:
                    return err
                events.append(self._event("engineering_change", session=session, seat="engineering",
                                          extra={"action": item["action"]}))
            elif kind == "ops":
                err = self._apply_ops(item["action"], params, session, events)
                if err:
                    return err
                events.append(self._event("policy_change", session=session, seat="ops",
                                          extra={"action": item["action"]}))
            elif kind == "eng_policy":
                seat = "engineering" if self.pilot.seats.get("engineering") == session else "helm"
                pol = self.eng_standby.set_policy(params["policy"], seat)
                events.append(self._event("eng_policy_changed", session=session, seat=seat,
                                          extra={"eng_policy": pol}))
            elif kind == "service":
                seat = "engineering" if self.pilot.seats.get("engineering") == session else "helm"
                try:
                    svc = self.sector.start_service(params["action"], self.docking)
                except ValueError as err:
                    return str(err)
                events.append(self._event("service_started", session=session, seat=seat,
                                          extra={"service": svc["kind"]}))
            elif kind == "cruise_skip":
                has_input = (self.pilot.throttle > 0.0 or any(self.pilot.translation) or any(self.pilot.rate))
                res = self.sector.set_cruise_rate(
                    params["rate"], self.systems, self.assist, self.docking,
                    self.salvos, self.tracks, has_input,
                )
                rate_val, deny_reason = res if isinstance(res, tuple) else (res, None)
                if deny_reason:
                    return deny_reason
                events.append(self._event("cruise_changed", session=session, seat="helm",
                                          extra={"cruise_rate": rate_val}))
            elif kind == "cut":
                self.pilot.latch(self.tick, "cut")
                if self.assist.abort("cut"):
                    events.append(self._event("assist_aborted", extra={"detail": "cut"}))
                events.append(self._event("cut", session=session, seat="helm"))
            elif kind == "assist":
                tid = self._resolve_target_id(params["mode"].upper(), params.get("target_id"))
                self.assist.engage(params["mode"], tid)
                events.append(self._event("assist_engaged", session=session, seat="helm",
                                          extra={"assist_mode": self.assist.mode, "target_id": tid}))
            elif kind == "fire":
                err = self._fire_forward_railgun(session, "helm", events)
                if err:
                    return err
            elif kind == "sas":
                self.systems.sas_enabled = bool(params["enabled"])
                events.append(self._event("sas_changed", session=session, seat="helm",
                                          extra={"sas_enabled": self.systems.sas_enabled}))
            elif kind == "dock_latch":
                ok, reason = self.docking.try_latch(self.motion)
                if not ok:
                    return reason
                self.pilot.latch(self.tick, "docked_latched")
                self.assist.abort("docked_latched")
                events.append(self._event("docked_latched", session=session, seat="helm"))
            elif kind == "undock":
                ok, reason = self.docking.undock()
                if not ok:
                    return reason
                self.pilot.latch(self.tick, "cut")
                events.append(self._event("undocked", session=session, seat="helm"))
        return None

    def _apply_ops(self, action, params, session, events=None):
        ev_out = events if events is not None else []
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
            elif action == "fire_forward":
                return self._fire_forward_railgun(session, "ops", ev_out)
            elif action == "launch_countermeasure":
                if self.systems.cm_ammo <= 0:
                    return "out_of_countermeasures"
                self.systems.cm_ammo -= 1
                self.cm_seq += 1
                lateral = rotate(self.motion.q, (0.0, 1.0, 0.2))
                vel = add(self.motion.velocity, scale(normalize(lateral), 14.0))
                self.countermeasures.append({
                    "id": f"cm_{self.cm_seq}",
                    "position_m": list(self.motion.position),
                    "velocity_mps": list(vel),
                    "ttl": 360,
                    "active": True,
                })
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
            h_subs = hostile.get("subsystems") if hostile else None
            neutralized = bool(h_subs and h_subs.mission_kill())
            if neutralized or self.dwell_ticks >= obj["dwell_ticks"]:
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

    def export_checkpoint(self):
        """Serialize deterministic ship & sector state only while docked/latched or safe stationary."""
        if not self.docking.latched and (self.pilot.armed or norm(self.motion.velocity) > 1.0):
            raise ValueError("checkpoint_requires_dock_or_safe_rest")
        return {
            "version": 1,
            "scenario_id": self.fixture,
            "hull_id": self.systems.hull_id,
            "seed": self.seed,
            "tick": self.tick,
            "position_m": list(self.motion.position),
            "velocity_mps": list(self.motion.velocity),
            "q": list(self.motion.q),
            "omega_body": list(self.motion.omega_body),
            "main_fuel_kg": self.systems.main_fuel_kg,
            "rcs_fuel_kg": self.systems.rcs_fuel_kg,
            "drive_temp_k": self.systems.drive_temp_k,
            "heatsink_temp_k": self.systems.heatsink_temp_k,
            "thermal_trip": self.systems.thermal_trip,
            "radiator_deployed": self.systems.radiator_deployed,
            "radiator_mode": self.systems.radiator_mode,
            "reactor_cap": self.systems.reactor_cap,
            "bus_split": dict(self.systems.bus_split),
            "pd_ammo": self.systems.pd_ammo,
            "railgun_ammo": self.systems.railgun_ammo,
            "cm_ammo": self.systems.cm_ammo,
            "sensors_health": self.sensors.health,
            "sensor_mode": self.sensors.mode,
            "banks": {k: b.status for k, b in self.systems.banks.items()},
            "subsystems": {k: {"health": n.health, "status": n.status} for k, n in self.subsystems.nodes.items()},
            "contacts": [
                {
                    "id": c["id"], "position_m": list(c["position_m"]), "velocity_mps": list(c["velocity_mps"]),
                    "hostile": bool(c.get("hostile", False)),
                    **({"subsystems": {sk: {"health": sn.health, "status": sn.status} for sk, sn in c["subsystems"].nodes.items()}} if "subsystems" in c else {}),
                }
                for c in self.contacts
            ],
            "active_berth_id": self.docking.berth.id if self.docking.berth else None,
            "dock_latched": self.docking.latched,
            "completed_contracts": list(self.sector.completed_contracts),
            "active_contract_id": self.sector.active_contract_id,
            "contracts": self.sector.contracts,
        }

    @classmethod
    def from_checkpoint(cls, data_or_path, *, solo_mode=True, join_token=None, epoch=None):
        data = json.loads(Path(data_or_path).read_text(encoding="utf-8")) if isinstance(data_or_path, (str, Path)) else data_or_path
        sim = cls(
            scenario_id=data["scenario_id"],
            seed=int(data.get("seed", 0)),
            epoch=epoch,
            solo_mode=solo_mode,
            join_token=join_token,
            hull_id=data.get("hull_id"),
        )
        sim.tick = int(data.get("tick", 0))
        sim.motion.position = tuple(float(x) for x in data["position_m"])
        sim.motion.velocity = tuple(float(x) for x in data["velocity_mps"])
        sim.motion.q = tuple(float(x) for x in data["q"])
        sim.motion.omega_body = tuple(float(x) for x in data.get("omega_body", ZERO))
        sim.systems.main_fuel_kg = float(data["main_fuel_kg"])
        sim.systems.rcs_fuel_kg = float(data["rcs_fuel_kg"])
        sim.systems.drive_temp_k = float(data["drive_temp_k"])
        sim.systems.heatsink_temp_k = float(data["heatsink_temp_k"])
        sim.systems.thermal_trip = bool(data["thermal_trip"])
        sim.systems.radiator_deployed = bool(data["radiator_deployed"])
        sim.systems.radiator_mode = str(data["radiator_mode"])
        sim.systems.reactor_cap = float(data["reactor_cap"])
        sim.systems.set_bus_split(data["bus_split"])
        sim.systems.pd_ammo = int(data["pd_ammo"])
        sim.systems.railgun_ammo = int(data["railgun_ammo"])
        sim.systems.cm_ammo = int(data["cm_ammo"])
        for k, st in data.get("banks", {}).items():
            if k in sim.systems.banks:
                sim.systems.banks[k].status = st
        if "sensors_health" in data:
            sim.sensors.health = float(data["sensors_health"])
        if "sensor_mode" in data:
            sim.sensors.set_mode(data["sensor_mode"])
        sim.subsystems = SubsystemSet(seed=sim.seed, initial=data.get("subsystems"))
        for saved_c in data.get("contacts", ()):
            live_c = sim._find_contact(saved_c["id"])
            if live_c:
                live_c["position_m"] = list(saved_c["position_m"])
                live_c["velocity_mps"] = list(saved_c["velocity_mps"])
                live_c["hostile"] = bool(saved_c.get("hostile", False))
                if "subsystems" in saved_c:
                    live_c["subsystems"] = SubsystemSet(seed=sim.seed, initial=saved_c["subsystems"])
        if data.get("active_berth_id") and data["active_berth_id"] in sim.sector.berth_ids:
            sim.sector.select_berth(data["active_berth_id"], sim.contacts, sim.docking)
        if data.get("dock_latched") and sim.docking.berth is not None:
            sim.docking.state = "HARD_LATCH"
            sim.docking.evaluate(sim.motion)
        sim.sector.completed_contracts = list(data.get("completed_contracts", []))
        sim.sector.active_contract_id = data.get("active_contract_id")
        if data.get("contracts"):
            sim.sector.contracts = {k: dict(v) for k, v in data["contracts"].items()}
        sim._refresh_tracks()
        return sim

    def snapshot(self):
        primary_id = self._primary_target_id()
        c = self._find_contact(primary_id)
        t_pos = tuple(c["position_m"]) if c else ZERO
        t_vel = tuple(c["velocity_mps"]) if c else ZERO
        distance, speed, closing = self.motion.relative(t_pos, t_vel)
        p = self.pilot
        self.subsystems.apply_player_sync(self.systems, self.sensors)
        bore_tid, _, bore_err_deg, bore_aligned = forward_boresight(self.motion, self.tracks, self.policy.target_id)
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
            "omega_body_rad_s": list(self.motion.omega_body),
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
            "ir_signature_kw": self.systems.ir_signature_kw(self.delivered),
            "tracks": self.tracks,
            "salvos": [list(s["position_m"]) for s in self.salvos if s["active"]],
            "projectiles": [list(pr["position_m"]) for pr in self.projectiles if pr["active"]],
            "boresight_target_id": bore_tid,
            "boresight_err_deg": bore_err_deg,
            "boresight_aligned": bore_aligned,
            "countermeasures": [list(cm["position_m"]) for cm in self.countermeasures if cm["active"]],
            "subsystems": self.subsystems.snapshot_dict(),
            "chat_log": list(self.chat_log),
            "draft_plan": self.last_draft,
            "draft_plans": dict(self.draft_plans),
            "gravity_sources": [g.to_dict() for g in self.gravity_sources],
            "berth_ids": list(self.sector.berth_ids),
        }
        snap.update(self.systems.snapshot_dict())
        snap.update(self.assist.snapshot_dict())
        snap.update(self.docking.snapshot_dict())
        snap.update(self.tether.snapshot_dict())
        snap.update(self.policy.snapshot_dict())
        snap.update(self.eng_standby.snapshot_dict())
        snap.update(self.sector.snapshot_dict())
        return snap
