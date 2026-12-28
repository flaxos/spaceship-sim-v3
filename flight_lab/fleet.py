"""Shared per-ship actor runtime for single-ship and multi-ship Horizon fleet scenarios."""
import math
from pathlib import Path
import json

from .assist import FlightAssist
from .compartments import CompartmentGraph
from .docking import Berth, DockingController
from .gravity import gravity_accel
from .hulls import VALID_HULLS, apply_loadout_to_hull, load_hull, validate_scenario_capabilities
from .mission_brief import build_mission_status
from .motion import ZERO, Motion, add, angle_between_vectors, attitude_euler_deg, bounded, clamp, dot, norm, normalize, rotate, rotate_inv, scale, sub
from .nav_guidance import compute_nav_guidance
from .nl_bridge import translate_intent
from .pdc import PdcBattery
from .policy import (
    PRECISION_DAMAGE_MULT,
    RAILGUN_SLUG_SPEED_MPS,
    VALID_POLICIES,
    CommandPolicy,
    ballistic_lead_position,
    forward_boresight,
    forward_boresight_solution,
)
from .probes import (
    MAX_ACTIVE_PROBES_PER_SHIP,
    PROBE_CAP_COST_MJ,
    make_probe,
    public_probes_for_ship,
    remote_observers_for_ship,
    trigger_probe_pulse,
)
from .scale_registry import hull_geometry
from .sector import SectorController
from .sensors import VALID_IFF_MODES, SensorSuite, ship_emission
from .shipos import HELP_TEXT, format_status
from .standby import EngineeringStandby
from .stations import StationManager
from .subsystems import SUBSYSTEM_KEYS, SubsystemSet
from .systems import DriveBank, ShipSystems
from .tether import TetherController
from .watch_officer import WatchOfficerRoster
from .wire import VERSION_V2

HZ = 60
DT = 1.0 / HZ


class ShipActor:
    """Authoritative per-ship simulation state sharing identical rules across every hull in a fleet."""

    def __init__(self, ship_cfg, manifest, *, epoch, seed, ceiling=1.0, solo_mode=True,
                 join_token=None, hull_id_override=None, loadout_id_override=None, sector_save_path=None,
                 shared_sequences=None, shared_authenticated=None, index=0):
        self.ship_id = str(ship_cfg.get("id", "lab_ship"))
        self.faction = str(ship_cfg.get("faction", "alpha"))
        self.manifest = manifest
        self.epoch = epoch
        self.seed = int(seed)
        self.sector_save_path = sector_save_path

        chosen_hull = hull_id_override or ship_cfg.get("hull_id")
        raw_hull = None
        if chosen_hull and chosen_hull != "lab_ship":
            raw_hull = load_hull(chosen_hull)
            per_ship_manifest = dict(manifest, enabled_seats=ship_cfg.get("enabled_seats", manifest["enabled_seats"]))
            validate_scenario_capabilities(raw_hull, per_ship_manifest)

        chosen_loadout = str(
            loadout_id_override
            or ship_cfg.get("loadout")
            or (raw_hull.get("default_loadout") if raw_hull else None)
            or "standard"
        ).lower()
        self.base_hull = dict(raw_hull) if raw_hull is not None else {
            "hull_id": "lab_ship",
            "role_class": "courier",
            "dry_mass_kg": float(ship_cfg.get("dry_mass_kg", 850.0)),
            "inertia_diag_kg_m2": list(ship_cfg.get("inertia_diag", (420.0, 950.0, 950.0))),
            "main_fuel_cap_kg": float(ship_cfg.get("main_fuel_kg", 120.0)),
            "rcs_fuel_cap_kg": float(ship_cfg.get("rcs_fuel_kg", 30.0)),
            "cargo_cap_kg": 200.0,
            "railgun_ammo_cap": int(ship_cfg.get("railgun_ammo", 12)),
            "torpedo_ammo_cap": int(ship_cfg.get("torpedo_ammo", 4)),
            "railgun_recoil_ns": float(ship_cfg.get("railgun_recoil_ns", 180.0)),
            "railgun_damage": 0.65,
            "avionics_mw": 0.5,
            "jammer_mw": 1.2,
            "hardpoints": {"pd_turrets": 1, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 8, "tether_winch": 1},
        }
        hull = apply_loadout_to_hull(raw_hull, chosen_loadout) if raw_hull is not None else (
            apply_loadout_to_hull(self.base_hull, chosen_loadout) if chosen_loadout != "standard" else None
        )

        def _h(key, default):
            if hull is not None and key in hull:
                return hull[key]
            if key in ship_cfg:
                return ship_cfg[key]
            return default

        inertia_diag = tuple(float(x) for x in _h(
            "inertia_diag", hull["inertia_diag_kg_m2"] if hull else (420.0, 950.0, 950.0)
        ))
        if raw_hull is None and hull is not None:
            inertia_diag = tuple(float(x) for x in hull["inertia_diag_kg_m2"])
        q_init = ship_cfg.get("q", (1.0, 0.0, 0.0, 0.0))
        q_norm = norm(q_init)
        q_tup = tuple(float(x) / q_norm for x in q_init) if q_norm > 0.0 else (1.0, 0.0, 0.0, 0.0)
        self.motion = Motion(
            position=tuple(float(x) for x in ship_cfg["position_m"]),
            velocity=tuple(float(x) for x in ship_cfg["velocity_mps"]),
            q=q_tup,
            inertia_diag=inertia_diag,
        )
        hbanks = hull["banks"] if hull and "banks" in hull else {}
        banks = {
            "a": DriveBank(
                "a", ship_cfg.get("bank_a_status", "NOMINAL"),
                float(hbanks.get("a", {}).get("rated_fraction", 0.5)),
                float(ship_cfg.get("bank_a_heat_multiplier", hbanks.get("a", {}).get("heat_multiplier", 1.0))),
            ),
            "b": DriveBank(
                "b", ship_cfg.get("bank_b_status", "NOMINAL"),
                float(hbanks.get("b", {}).get("rated_fraction", 0.5)),
                float(ship_cfg.get("bank_b_heat_multiplier", hbanks.get("b", {}).get("heat_multiplier", 1.0))),
            ),
        }
        bus_split = ship_cfg.get("bus_split") or (hull.get("bus_split") if hull else None)
        main_cap = float(hull["main_fuel_cap_kg"]) if hull else float(ship_cfg.get("main_fuel_kg", 120.0))
        rcs_cap = float(hull["rcs_fuel_cap_kg"]) if hull else float(ship_cfg.get("rcs_fuel_kg", 30.0))
        default_main = float(hull["main_fuel_cap_kg"]) if hull else 120.0
        default_rcs = float(hull["rcs_fuel_cap_kg"]) if hull else 30.0
        pd_t = int(hull["hardpoints"].get("pd_turrets", 1)) if hull else 1
        pdc_spec = hull.get("pdc_spec") if (hull and isinstance(hull.get("pdc_spec"), dict)) else None
        if pdc_spec is not None:
            pd_cap = pd_t * int(pdc_spec.get("bursts_per_turret", 24))
        else:
            pd_cap = (48 if pd_t >= 4 else pd_t * 24) if hull else 24
        rg_cap_draw_mj = float(hull.get("railgun_cap_draw_mj", 2.5)) if hull else 2.5
        pd_cap_mj = 18.0 if (hull and pd_t >= 4) else 12.0
        if hull and "railgun_cap_draw_mj" in hull:
            pd_cap_mj = max(pd_cap_mj, round(rg_cap_draw_mj * 1.5, 1))
        mine_mult_init = float(hull.get("mining_yield_multiplier", 1.0)) if hull else 1.0
        if mine_mult_init > 1.05:
            pd_cap_mj = max(pd_cap_mj, round(12.0 * mine_mult_init * 0.65, 1))
        cm_cap = int(hull["hardpoints"].get("cm_racks", 8)) if hull else 8
        prb_cap = int(hull.get("probe_ammo_cap", 4)) if hull else int(ship_cfg.get("probe_ammo", 4))
        rg_cap = int(hull.get("railgun_ammo_cap", 12)) if hull else int(ship_cfg.get("railgun_ammo", 12))
        trp_cap = int(hull.get("torpedo_ammo_cap", 0)) if hull else int(ship_cfg.get("torpedo_ammo", 4))
        ord_cap = int(hull.get("ordnance_ammo_cap", 0)) if hull else int(ship_cfg.get("ordnance_ammo_cap", 0))
        role_cls = hull["role_class"] if hull else "courier"
        spare_cap = 10 if role_cls in ("tug", "mining", "cruiser") else (6 if role_cls in ("destroyer", "research") else 3)
        is_custom_hull = bool(hull and hull["hull_id"] not in VALID_HULLS and hull["hull_id"] != "lab_ship")
        vis_model = str(hull.get("visual_model", "")) if (hull and hull.get("visual_model")) else ""
        bcls_override = str(hull.get("geometry", {}).get("bridge_class", "")) if is_custom_hull else ""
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
            physics_model=str(ship_cfg.get("physics_model", "expanse_v1" if raw_hull else "kinematic")),
            rcs_torque_nm=float(_h("rcs_torque_nm", 240.0)),
            max_safe_g=float(_h("max_safe_g", 1.5)),
            unlimited_rcs=bool(ship_cfg.get("unlimited_rcs", manifest.get("unlimited_rcs", False))),
            reactor_max_mw=float(_h("reactor_max_mw", 10.0)),
            heatsink_max_k=float(_h("heatsink_max_k", 480.0)),
            radiator_area_m2=float(hull.get("radiator_area_m2", 18.0)) if hull else 18.0,
            avionics_mw=float(hull.get("avionics_mw", 0.5)) if hull else 0.5,
            jammer_mw=float(hull.get("jammer_mw", 1.2)) if hull else 1.2,
            pd_capacitor_mj=pd_cap_mj,
            pd_capacitor_max_mj=pd_cap_mj,
            pd_ammo=min(pd_cap, int(ship_cfg.get("pd_ammo", pd_cap))) if hull else int(ship_cfg.get("pd_ammo", 24)),
            pd_ammo_cap=pd_cap,
            cm_ammo=min(cm_cap, int(ship_cfg.get("cm_ammo", cm_cap))) if hull else int(ship_cfg.get("cm_ammo", 8)),
            cm_ammo_cap=cm_cap,
            probe_ammo=min(prb_cap, int(ship_cfg.get("probe_ammo", prb_cap))) if hull else int(ship_cfg.get("probe_ammo", prb_cap)),
            probe_ammo_cap=prb_cap,
            spare_parts=min(spare_cap, int(ship_cfg.get("spare_parts", spare_cap))),
            spare_parts_cap=spare_cap,
            weapon_mount=str(hull.get("weapon_mount", ship_cfg.get("weapon_mount", "FIXED_FORWARD"))) if hull else str(ship_cfg.get("weapon_mount", "FIXED_FORWARD")),
            weapon_gimbal_deg=float(hull.get("weapon_gimbal_deg", ship_cfg.get("weapon_gimbal_deg", 0.0))) if hull else float(ship_cfg.get("weapon_gimbal_deg", 0.0)),
            railgun_ammo=min(rg_cap, int(ship_cfg.get("railgun_ammo", rg_cap))) if hull else int(ship_cfg.get("railgun_ammo", rg_cap)),
            railgun_ammo_cap=rg_cap,
            railgun_recoil_ns=float(hull.get("railgun_recoil_ns", ship_cfg.get("railgun_recoil_ns", 180.0))) if hull else float(ship_cfg.get("railgun_recoil_ns", 180.0)),
            railgun_damage=float(hull.get("railgun_damage", 0.65)) if hull else 0.65,
            railgun_muzzle_mps=float(hull.get("railgun_muzzle_mps", RAILGUN_SLUG_SPEED_MPS)) if hull else RAILGUN_SLUG_SPEED_MPS,
            railgun_cooldown_ticks=int(hull.get("railgun_cooldown_ticks", 0)) if hull else 0,
            railgun_cap_draw_mj=rg_cap_draw_mj,
            railgun_waste_heat_mj=float(hull.get("railgun_waste_heat_mj", 0.0)) if hull else 0.0,
            torpedo_ammo=min(trp_cap, int(ship_cfg.get("torpedo_ammo", trp_cap))) if hull else int(ship_cfg.get("torpedo_ammo", trp_cap)),
            torpedo_ammo_cap=trp_cap,
            ordnance_family=str(hull.get("ordnance_family", "")) if hull else "",
            ordnance_variant=str(hull.get("ordnance_variant", "")) if hull else "",
            ordnance_ammo=min(ord_cap, int(ship_cfg.get("ordnance_ammo", ord_cap))) if hull else 0,
            ordnance_ammo_cap=ord_cap,
            hull_id=hull["hull_id"] if hull else "lab_ship",
            role_class=hull["role_class"] if hull else "courier",
            visual_model=vis_model,
            bridge_class_override=bcls_override,
            loadout_id=hull.get("loadout_id", chosen_loadout) if hull else chosen_loadout,
            cabin_class=str(hull.get("cabin_class", "SECOND_CLASS")) if hull else "SECOND_CLASS",
            signature_multiplier=float(hull.get("signature_multiplier", 1.0)) if hull else 1.0,
            sensor_range_multiplier=float(hull.get("sensor_range_multiplier", 1.0)) if hull else 1.0,
            mining_yield_multiplier=float(hull.get("mining_yield_multiplier", 1.0)) if hull else 1.0,
            cargo_cap_kg=float(hull.get("cargo_cap_kg", 200.0)) if hull else 200.0,
            cargo_kg=min(float(hull.get("cargo_cap_kg", 200.0)) if hull else 200.0, float(ship_cfg.get("cargo_kg", 0.0))),
            hardpoints=dict(hull["hardpoints"]) if hull else {"pd_turrets": 1, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 8, "tether_winch": 1},
            banks=banks,
            **(dict(bus_split=dict(bus_split)) if bus_split else {}),
        )
        self.sector = SectorController(manifest)
        self.subsystems = SubsystemSet(seed=self.seed + index * 31, initial=ship_cfg.get("subsystems"))
        self.compartments = CompartmentGraph()
        self.tether = TetherController(max_tension_n=float(ship_cfg.get("tether_max_n", 450.0)))
        seats = ship_cfg.get("enabled_seats", manifest["enabled_seats"])
        self.pilot = StationManager(
            epoch,
            enabled_seats=seats,
            solo_mode=solo_mode,
            join_token=join_token,
            shared_sequences=shared_sequences,
            shared_authenticated=shared_authenticated,
        )
        self.assist = FlightAssist()
        berth_cfg = manifest.get("berth")
        berth = Berth(
            id=berth_cfg["id"],
            position_m=tuple(float(x) for x in berth_cfg["position_m"]),
            velocity_mps=tuple(float(x) for x in berth_cfg.get("velocity_mps", ZERO)),
            forward_world=tuple(float(x) for x in berth_cfg.get("forward_world", (-1.0, 0.0, 0.0))),
            up_world=tuple(float(x) for x in berth_cfg.get("up_world", (0.0, 0.0, 1.0))),
        ) if berth_cfg else None
        self.docking = DockingController(berth)
        self.sensors = SensorSuite(seed=self.seed + index * 17, config=manifest.get("sensor_config"))
        if ship_cfg.get("sensor_mode"):
            self.sensors.set_mode(ship_cfg["sensor_mode"])
        self.policy = CommandPolicy()
        if ship_cfg.get("initial_policy"):
            init_pol = str(ship_cfg["initial_policy"]).upper()
            if init_pol in VALID_POLICIES:
                self.policy.policy = init_pol
                self.policy.target_id = ship_cfg.get("initial_policy_target")
        self.pdc = PdcBattery(int(self.systems.hardpoints.get("pd_turrets", 1)), pdc_spec=pdc_spec)
        if ship_cfg.get("initial_pdc_mode"):
            self.pdc.set_mode(ship_cfg["initial_pdc_mode"])
        self.iff_mode = str(ship_cfg.get("iff_mode", "COALITION")).upper()
        if self.iff_mode not in VALID_IFF_MODES:
            self.iff_mode = "COALITION"
        self.iff_code = str(ship_cfg.get("iff_code", self.ship_id.upper()))
        self.iff_compromised = False
        self.eng_standby = EngineeringStandby()
        self.chat_log = []
        self.chat_seq = 0
        self.draft_seq = 0
        self.draft_plans = {}
        self.last_draft = None
        self.salvos = []
        self.tracks = {}
        self.pending_tether_force = ZERO
        self.precomputed_tether = None
        self.fleet_order = "MANUAL"
        self.fleet_order_target = None
        self.target_subsystem = None
        self.fc_target_id = None
        self.fc_state = "IDLE"
        self.fc_progress = 0.0
        self.fc_break_reason = ""
        self.fc_broken_ticks = 0
        self.fc_salvo_size = 2
        self.salvo_queue = []
        self.rail_align_request = None
        self.alert_condition = str(ship_cfg.get("alert_condition", "GREEN")).upper()
        if self.alert_condition not in ("GREEN", "YELLOW", "RED"):
            self.alert_condition = "GREEN"
        self.dc_priority_deck = None
        self.watch_officers = WatchOfficerRoster(
            self.pilot.enabled_seats,
            salvo_hold_until_tick=int(ship_cfg.get("ai_salvo_hold_until_tick", 0)),
            designate_hold_until_tick=int(ship_cfg.get("ai_designate_hold_until_tick", 0)),
        )
        init_wo = ship_cfg.get("initial_watch_officers")
        if isinstance(init_wo, dict):
            for wo_seat, wo_doc in init_wo.items():
                if str(wo_seat).lower() in self.watch_officers.officers:
                    self.watch_officers.configure(str(wo_seat).lower(), True, str(wo_doc).upper())

        self.requested = 0.0
        self.available, _, _ = self.systems.available_limits(DT)
        self.delivered = 0.0
        self.rcs_requested = ZERO
        self.rcs_force = ZERO
        self.angular_rate = ZERO
        self.reasons = ["unowned"]
        self.alerts = []
        self.alert_seq = 0
        self.cic_pins = []
        self.cic_pin_seq = 0
        self.dwell_ticks = 0
        self.player_hit_seq = 0
        self.crew_changes = []

    def event(self, tick, reason, session=None, seat=None, extra=None):
        ev = {
            "v": VERSION_V2, "type": "event", "epoch": self.epoch,
            "session": session, "tick": tick, "revision": tick,
            "seq": self.pilot.last_applied_seq, "reason": reason,
            "ship_id": self.ship_id,
        }
        if seat is not None:
            ev["seat"] = seat
        if extra:
            ev.update(extra)
        return ev

    def add_alert(self, tick, severity, code, text):
        if any(a["code"] == code and not a["acked"] for a in self.alerts):
            return
        self.alert_seq += 1
        self.alerts.append({
            "id": str(self.alert_seq),
            "tick": tick,
            "severity": severity,
            "code": code,
            "text": text,
            "acked": False,
        })
        if len(self.alerts) > 16:
            self.alerts.pop(0)

    def apply_cic_pin(self, tick, seat, act):
        """Manage shared multi-crew CIC tactical pins (max 6 per ship, FoW-safe, replayable)."""
        mode = str(act.get("action", "")).lower()
        if mode == "clear":
            self.cic_pins.clear()
            return None, {"action": "clear", "count": 0}
        if mode == "remove":
            pid = str(act.get("pin_id") or "")
            before = len(self.cic_pins)
            self.cic_pins = [p for p in self.cic_pins if p["id"] != pid]
            if len(self.cic_pins) == before:
                return f"unknown_pin:{pid}", None
            return None, {"action": "remove", "pin_id": pid}
        if mode != "add":
            return f"invalid_cic_pin_action:{mode}", None
        kind = str(act.get("kind") or "WAYPOINT").upper()
        if kind not in ("THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS"):
            return f"invalid_pin_kind:{kind}", None
        tid = act.get("target_id")
        pos = act.get("position_m")
        if tid:
            tr = self.tracks.get(tid)
            if tr is None or tr.get("lost") or tr.get("bearing_only"):
                return "target_lost", None
            pos_out = [round(float(x), 1) for x in tr["position_m"]]
        elif isinstance(pos, (list, tuple)) and len(pos) == 3:
            pos_out = [round(float(x), 1) for x in pos]
        else:
            return "pin_target_or_position_required", None
        raw_lbl = str(act.get("label") or (tid.upper() if tid else kind)).strip()[:24]
        self.cic_pin_seq += 1
        pin = {
            "id": f"pin_{self.cic_pin_seq}",
            "kind": kind,
            "label": raw_lbl or kind,
            "seat": str(seat or "helm"),
            "target_id": tid if tid else None,
            "position_m": pos_out,
            "tick": int(tick),
        }
        self.cic_pins.append(pin)
        if len(self.cic_pins) > 6:
            self.cic_pins.pop(0)
        return None, pin

    def as_contact(self):
        return {
            "id": self.ship_id,
            "kind": "ship",
            "hostile": False,
            "faction": self.faction,
            "position_m": list(self.motion.position),
            "velocity_mps": list(self.motion.velocity),
            "forward_world": list(rotate(self.motion.q, (1.0, 0.0, 0.0))),
            "up_world": list(rotate(self.motion.q, (0.0, 0.0, 1.0))),
            "mass_kg": self.systems.mass_kg,
            "emission": ship_emission(self.systems, self.delivered, self.sensors.mode, ping_active=(self.sensors.ping_active_ticks > 0)),
            "jammer_active": self.systems.jammer_active(),
            "iff_mode": self.iff_mode,
            "iff_code": self.iff_code,
            "hull_id": self.systems.hull_id,
            "subsystems": self.subsystems,
        }

    def refresh_tracks(self, tick, contacts, other_ships=(), countermeasures=(), gravity_sources=(), *, sensor_scale=1.0, events=None, probes=()):
        obs = list(contacts)
        for other in other_ships:
            if other.ship_id == self.ship_id:
                continue
            item = other.as_contact()
            item["hostile"] = (other.faction != self.faction) and not other.subsystems.mission_kill()
            obs.append(item)
        rem_obs = remote_observers_for_ship(probes, self.ship_id, self.faction) if probes else ()
        self.tracks = self.sensors.update(
            tick, self.motion.position, self.motion.velocity, self.systems, obs,
            countermeasures=countermeasures, gravity_sources=gravity_sources,
            sensor_scale=sensor_scale, remote_observers=rem_obs,
        )
        for sev_ev in self.sensors.drain_events():
            kind = sev_ev.get("kind")
            if kind == "thermal_flare_detected":
                bu = sev_ev.get("bearing_unit") or [1.0, 0.0, 0.0]
                brg = int(round((math.degrees(math.atan2(-float(bu[1]), float(bu[0]))) % 360.0))) % 360
                txt = f"Unidentified drive flare near {brg:03d}° — beyond tracking range (range & ID unknown)"
                self.add_alert(tick, "INFO", "thermal_flare_detected", txt)
                if events is not None:
                    events.append(self.event(tick, "thermal_flare_detected", extra={
                        "flare_id": sev_ev.get("flare_id"), "bearing_deg": brg,
                        "band": sev_ev.get("band"), "cone_deg": sev_ev.get("cone_deg"),
                    }))
            elif kind == "track_promoted":
                txt = str(sev_ev.get("text", "Thermal flare resolved to track"))
                self.add_alert(tick, "INFO", "track_promoted", txt)
                if events is not None:
                    prom_extra = {
                        "target_id": sev_ev.get("target_id"), "flare_id": sev_ev.get("flare_id"),
                        "quality": sev_ev.get("quality"),
                    }
                    if sev_ev.get("via"):
                        prom_extra["via"] = sev_ev["via"]
                    if sev_ev.get("probe_id"):
                        prom_extra["probe_id"] = sev_ev["probe_id"]
                    events.append(self.event(tick, "track_promoted", extra=prom_extra))
            elif kind == "track_lost" and tick > 1:
                tid = str(sev_ev.get("target_id", "contact"))
                pretty_tid = tid.replace("_", " ").title()
                why = str(sev_ev.get("reason", "out_of_range")).replace("_", " ")
                txt = f"Track lost: {pretty_tid} ({why}) — holding last-known position"
                self.add_alert(tick, "WARNING", "track_lost", txt)
                if events is not None:
                    events.append(self.event(tick, "track_lost", extra={
                        "target_id": tid, "lost_reason": sev_ev.get("reason"),
                    }))
        return self.tracks

    def _bal(self, world, key):
        bal = getattr(world, "balance", None)
        return float(bal.get(key, 1.0)) if isinstance(bal, dict) else 1.0

    def _refresh_world_tracks(self, tick, world):
        self.refresh_tracks(
            tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources,
            sensor_scale=self._bal(world, "sensor_range_scale"),
            probes=getattr(world, "probes", ()),
        )

    def resolve_target_id(self, mode, target_id, default_target_id):
        if target_id:
            return target_id
        if mode == "ALIGN_TARGET":
            if self.policy.target_id:
                return self.policy.target_id
            for cid, tr in self.tracks.items():
                if tr.get("hostile") and not tr.get("lost"):
                    return cid
        return default_target_id

    def apply_course_action(self, tick, session, act, events, *, gravity_sources=()):
        dest = act.get("destination")
        tid = act.get("target_id")
        if dest is None and tid is None:
            self.assist.clear_course()
            events.append(self.event(tick, "course_cleared", session=session, seat="helm"))
            return None
        tr = None
        if tid:
            tr = self.tracks.get(tid)
            if tr is None or tr.get("lost"):
                return "target_lost"
        plan = self.assist.compute_course_plan(
            self.motion, self.systems,
            destination_m=dest, target_id=tid, target_state=tr,
            max_throttle=act.get("max_throttle", 1.0),
            arrival_mode=act.get("arrival_mode", "RENDEZVOUS"),
            via_waypoints=act.get("via") or (),
            gravity_sources=gravity_sources,
            dt=DT,
        )
        execute = bool(act.get("execute", False))
        self.assist.stage_course(plan, execute=execute)
        ev_reason = "course_executed" if execute else "course_plotted"
        events.append(self.event(tick, ev_reason, session=session, seat="helm", extra={
            "target_id": plan["target_id"], "arrival_mode": plan["arrival_mode"],
            "range_m": plan["range_m"], "dv_mps": plan["dv_mps"],
            "leg_count": plan["leg_count"], "hazard_body": plan["hazard_body"],
        }))
        return None

    def fire_forward_railgun(self, tick, session, seat, events, world):
        """Launch a ballistic spinal slug along fixed +X nose (0 deg) or within installed tracking-gimbal cone."""
        if self.docking.latched:
            return "docked_latched"
        if self.systems.hardpoints.get("railguns", 1) < 1 and self.systems.railgun_ammo_cap == 0:
            return "no_railgun"
        if self.subsystems.node("pd_turret").status == "DESTROYED":
            return "weapon_destroyed"
        if self.systems.railgun_ammo <= 0:
            return "out_of_ammo"
        cap_draw = float(self.systems.railgun_cap_draw_mj)
        if self.systems.pd_capacitor_mj < cap_draw:
            return "capacitor_low"
        if self.policy.engage_cooldown_ticks > 0:
            return "weapon_cycling"
        self.systems.railgun_ammo -= 1
        self.systems.pd_capacitor_mj -= cap_draw
        if self.systems.railgun_waste_heat_mj > 0.0:
            self.systems.heatsink_temp_k = min(
                self.systems.heatsink_max_k,
                self.systems.heatsink_temp_k + float(self.systems.railgun_waste_heat_mj) * 1.8,
            )
        cd_ticks = int(self.systems.railgun_cooldown_ticks)
        if cd_ticks > 0:
            self.policy.engage_cooldown_ticks = cd_ticks
        else:
            self.policy.engage_cooldown_ticks = 24 if self.systems.hardpoints.get("railguns", 1) >= 2 else 35
        self.policy.shots_fired += 1
        world.proj_seq += 1
        slug_speed = float(self.systems.railgun_muzzle_mps)
        fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
        shot_dir = fwd
        gimbal_used = 0.0
        g_max = float(self.systems.weapon_gimbal_deg)
        if g_max > 0.0 and self.systems.sensors_online and self.sensors.health > 0.05:
            cand_ids = []
            if self.policy.target_id:
                cand_ids.append(self.policy.target_id)
            prim = world.primary_target_id(self)
            if prim and prim not in cand_ids:
                cand_ids.append(prim)
            for cid, tr in self.tracks.items():
                if tr.get("hostile") and not tr.get("lost") and cid not in cand_ids:
                    cand_ids.append(cid)
            for cid in cand_ids:
                tr = self.tracks.get(cid)
                if not tr or tr.get("lost") or tr.get("bearing_only") or tr.get("position_m") is None:
                    continue
                if tr.get("kind") in ("beacon", "berth"):
                    continue
                if not tr.get("hostile") and cid != self.policy.target_id:
                    continue
                aim_pos = ballistic_lead_position(
                    self.motion.position, self.motion.velocity,
                    tuple(tr["position_m"]), tuple(tr.get("velocity_mps") or ZERO),
                    slug_speed, gravity_sources=world.gravity_sources,
                )
                lead_dir = normalize(sub(aim_pos, self.motion.position), fallback=fwd)
                ang_deg = math.degrees(angle_between_vectors(fwd, lead_dir))
                if ang_deg <= g_max + 1e-6:
                    shot_dir = lead_dir
                    gimbal_used = round(ang_deg, 2)
                    break
        vel = add(self.motion.velocity, scale(shot_dir, slug_speed))
        slug_id = f"slug_{world.proj_seq}"
        prefer_bore_tid = (self.rail_align_request or {}).get("target_id") or self.fc_target_id or self.policy.target_id
        bore_sol = forward_boresight_solution(
            self.motion, self.tracks, prefer_bore_tid,
            lead_speed=slug_speed, gravity_sources=world.gravity_sources, gimbal_deg=g_max,
        )
        is_precision = bool(
            self.target_subsystem
            and (
                (gimbal_used > 0.0)
                or (bore_sol is not None and bool(bore_sol.get("precision", False)))
            )
        )
        slug_dmg = round(float(self.systems.railgun_damage) * (PRECISION_DAMAGE_MULT if is_precision else 1.0), 4)
        world.projectiles.append({
            "id": slug_id,
            "owner_ship": self.ship_id,
            "faction": self.faction,
            "position_m": list(self.motion.position),
            "velocity_mps": list(vel),
            "ttl": 90,
            "damage": slug_dmg,
            "target_subsystem": self.target_subsystem if is_precision else None,
            "precision": is_precision,
            "active": True,
        })
        dv = -self.systems.railgun_recoil_ns / max(1.0, self.systems.mass_kg)
        self.motion.velocity = add(self.motion.velocity, scale(shot_dir, dv))
        self.iff_compromised = True
        ev_extra = {"slug_id": slug_id}
        if g_max > 0.0:
            ev_extra["gimbal_deg"] = gimbal_used
        if is_precision:
            ev_extra["precision"] = True
            ev_extra["target_subsystem"] = self.target_subsystem
        events.append(self.event(tick, "railgun_fired", session=session, seat=seat, extra=ev_extra))
        return None

    def request_rail_align(self, tick, session, seat, params, events, world):
        """Coordinate authentic fixed spinal railgun boresight alignment between CIC and Helm."""
        if self.docking.latched:
            return "docked_latched"
        if self.systems.hardpoints.get("railguns", 1) < 1 and self.systems.railgun_ammo_cap == 0:
            return "no_railgun"
        if self.subsystems.node("pd_turret").status == "DESTROYED":
            return "weapon_destroyed"
        if self.systems.railgun_ammo <= 0:
            return "out_of_ammo"
        tid = str(params.get("target_id") or self.fc_target_id or self.policy.target_id or "").strip()
        if not tid:
            for cid, tr in self.tracks.items():
                if tr.get("hostile") and not tr.get("lost") and not tr.get("bearing_only"):
                    tid = cid
                    break
        if not tid:
            return "no_target"
        tr = self.tracks.get(tid)
        if tr is None or tr.get("lost") or tr.get("bearing_only") or tr.get("position_m") is None:
            return "target_lost"
        raw_sub = params.get("subsystem")
        if raw_sub is not None:
            if str(raw_sub).lower() in ("", "auto", "none"):
                self.target_subsystem = None
            elif str(raw_sub).lower() in SUBSYSTEM_KEYS:
                self.target_subsystem = str(raw_sub).lower()
        other_human_helm = (self.pilot.owner is not None and self.pilot.owner != session)
        auto_fire = bool(params.get("auto_fire", not other_human_helm)) and (not other_human_helm)
        mode = "HELM_CUE" if other_human_helm else "AUTO_SLEW"
        self.rail_align_request = {
            "target_id": tid,
            "subsystem": self.target_subsystem,
            "requester_session": session,
            "requester_seat": seat,
            "mode": mode,
            "auto_fire": auto_fire,
            "expires_tick": int(tick) + 720,
            "aligned_since_tick": None,
        }
        sub_lbl = f" ({self.target_subsystem.replace('_', ' ').upper()})" if self.target_subsystem else ""
        if mode == "AUTO_SLEW":
            self.assist.engage("ALIGN_TARGET", tid, max_ticks=720)
            self.add_alert(tick, "INFO", "rail_align_requested", f"Aligning spinal railgun on {tid}{sub_lbl}")
        else:
            self.add_alert(tick, "WARNING", "rail_align_requested", f"CIC rail align request: line nose on {tid}{sub_lbl}")
        events.append(self.event(tick, "rail_align_requested", session=session, seat=seat, extra={
            "target_id": tid,
            "subsystem": self.target_subsystem,
            "mode": mode,
            "auto_fire": auto_fire,
        }))
        return None

    def cancel_rail_align(self, tick, session, seat, events, *, reason="cancelled"):
        rar = self.rail_align_request
        if rar is None:
            return
        self.rail_align_request = None
        if rar.get("mode") == "AUTO_SLEW" and self.assist.mode == "ALIGN_TARGET":
            self.assist.abort(f"rail_align_{reason}")
        events.append(self.event(tick, "rail_align_cleared", session=session, seat=seat, extra={
            "target_id": rar.get("target_id"), "detail": reason,
        }))

    def _step_rail_align(self, tick, events, world):
        rar = self.rail_align_request
        if rar is None:
            return
        tid = rar.get("target_id")
        tr = self.tracks.get(tid) if tid else None
        if tick > int(rar.get("expires_tick", 0)):
            self.cancel_rail_align(tick, rar.get("requester_session"), rar.get("requester_seat", "ops"), events, reason="expired")
            return
        if tr is None or tr.get("lost") or tr.get("bearing_only") or tr.get("position_m") is None:
            self.cancel_rail_align(tick, rar.get("requester_session"), rar.get("requester_seat", "ops"), events, reason="target_lost")
            return
        if rar.get("mode") == "AUTO_SLEW":
            if self.assist.mode != "ALIGN_TARGET" or self.assist.target_id != tid:
                # Manual Helm takeover or assist abort cleanly cancels AUTO_SLEW
                self.rail_align_request = None
                return
            if not rar.get("auto_fire", False):
                return
            bore_sol = forward_boresight_solution(
                self.motion, self.tracks, tid,
                gravity_sources=world.gravity_sources, gimbal_deg=self.systems.weapon_gimbal_deg,
            )
            if bore_sol and bore_sol.get("aligned"):
                if rar.get("aligned_since_tick") is None:
                    rar["aligned_since_tick"] = int(tick)
                want_prec = bool(self.target_subsystem)
                settled_prec = bool(bore_sol.get("precision", False))
                dwell = int(tick) - int(rar["aligned_since_tick"])
                if (not want_prec) or settled_prec or dwell >= 45:
                    if self.systems.pd_capacitor_mj >= 2.5 and self.policy.engage_cooldown_ticks <= 0:
                        err = self.fire_forward_railgun(tick, rar.get("requester_session"), rar.get("requester_seat", "ops"), events, world)
                        self.rail_align_request = None
                        if self.assist.mode == "ALIGN_TARGET":
                            self.assist.abort("rail_fired" if not err else f"rail_{err}")

    def designate_target(self, tick, session, seat, target_id, events, world):
        """Designate or clear the active fire-control weapon lock target."""
        raw = str(target_id or "").strip()
        if not raw or raw.lower() in ("none", "clear", "unlock"):
            was_tgt = self.fc_target_id
            self.fc_target_id = None
            self.fc_state = "IDLE"
            self.fc_progress = 0.0
            self.fc_break_reason = ""
            self.fc_broken_ticks = 0
            if was_tgt:
                events.append(self.event(tick, "lock_cleared", session=session, seat=seat, extra={"target_id": was_tgt}))
            return None
        if not self.systems.sensors_online or self.sensors.health <= 0.05:
            return "no_sensor_lock"
        tid = self.resolve_target_id("ALIGN_TARGET", raw, world.primary_target_id(self))
        tr = self.tracks.get(tid) if tid else None
        if tr is None or tr.get("lost") or tr.get("bearing_only"):
            return "target_lost"
        if tr.get("kind") in ("beacon", "berth"):
            return "invalid_lock_target"
        if self.fc_target_id == tid and self.fc_state == "LOCKED":
            return None
        self.fc_target_id = tid
        self.fc_state = "ACQUIRING"
        self.fc_progress = 0.0
        self.fc_break_reason = ""
        self.fc_broken_ticks = 0
        if self.policy.policy != "SILENT_COAST":
            self.policy.target_id = tid
        events.append(self.event(tick, "lock_started", session=session, seat=seat, extra={"target_id": tid}))
        return None

    def _break_fire_control_lock(self, tick, reason, events):
        prev_tid = self.fc_target_id
        self.fc_state = "BROKEN"
        self.fc_progress = 0.0
        self.fc_break_reason = str(reason)
        self.fc_broken_ticks = 120
        label_map = {
            "cm_spoof": "enemy chaff/flare countermeasure",
            "occluded": "line-of-sight occlusion",
            "sensors_offline": "sensors offline",
            "jammed": "hostile ECM jamming",
            "track_lost": "sensor track lost",
            "track_degraded": "coarse track degradation",
        }
        why = label_map.get(reason, str(reason))
        pretty_tid = str(prev_tid or "target").replace("_", " ").title()
        self.add_alert(tick, "WARNING", "lock_broken", f"Fire-control lock broken on {pretty_tid} ({why})")
        events.append(self.event(tick, "lock_broken", extra={"target_id": prev_tid, "detail": reason}))

    def _step_fire_control(self, tick, world, events):
        """Advance weapon lock-on acquisition, CM/jam lock-break, and staggered ripple salvo launches."""
        if self.fc_state == "BROKEN":
            self.fc_broken_ticks -= 1
            if self.fc_broken_ticks <= 0:
                self.fc_state = "IDLE"
                self.fc_target_id = None
                self.fc_break_reason = ""
                self.fc_progress = 0.0
        elif self.fc_target_id and self.fc_state in ("ACQUIRING", "LOCKED"):
            if not self.systems.sensors_online or self.sensors.health <= 0.05:
                self._break_fire_control_lock(tick, "sensors_offline", events)
            else:
                tr = self.tracks.get(self.fc_target_id)
                if tr is None or tr.get("lost") or tr.get("bearing_only") or tr.get("position_m") is None:
                    why = "occluded" if (tr and tr.get("occluded")) else "track_lost"
                    self._break_fire_control_lock(tick, why, events)
                else:
                    t_pos = tuple(tr["position_m"])
                    t_rng = float(tr.get("range_m") or norm(sub(t_pos, self.motion.position)))
                    ping_active = self.sensors.ping_active_ticks > 0
                    cm_spoofed = False
                    if not (ping_active and t_rng < 1800.0):
                        for cm in world.countermeasures:
                            if not cm.get("active", True):
                                continue
                            if cm.get("owner_ship") == self.fc_target_id or (cm.get("faction") is not None and cm.get("faction") != self.faction):
                                if norm(sub(t_pos, tuple(cm["position_m"]))) <= 700.0:
                                    cm_spoofed = True
                                    break
                    if cm_spoofed:
                        self._break_fire_control_lock(tick, "cm_spoof", events)
                    else:
                        lq = str(tr.get("lock_quality", "COARSE"))
                        jammed = bool(tr.get("jammed", False))
                        if ping_active:
                            rate, cap = 1.55, 1.0
                        elif lq == "LOCKED" and not jammed:
                            rate = 0.92 if self.sensors.mode == "ACTIVE" else 0.50
                            cap = 1.0
                        elif lq == "LOCKED" and jammed:
                            rate = 0.65 if self.sensors.mode == "ACTIVE" else 0.25
                            cap = 1.0 if (self.sensors.mode == "ACTIVE" and t_rng <= 3800.0) else 0.55
                        else:
                            rate = 0.35 if self.sensors.mode == "ACTIVE" else 0.18
                            cap = 0.55
                        if self.fc_progress < cap:
                            self.fc_progress = min(cap, self.fc_progress + rate * DT)
                        elif cap < 1.0 and self.fc_state == "LOCKED":
                            self.fc_progress = max(cap, self.fc_progress - 0.35 * DT)
                            if self.fc_progress < 0.72:
                                self._break_fire_control_lock(tick, "jammed" if jammed else "track_degraded", events)
                        if self.fc_state == "ACQUIRING" and self.fc_progress >= 0.999:
                            self.fc_progress = 1.0
                            self.fc_state = "LOCKED"
                            self.fc_break_reason = ""
                            pretty_tid = str(self.fc_target_id or "target").replace("_", " ").title()
                            self.add_alert(tick, "INFO", "lock_acquired", f"Solid fire-control lock on {pretty_tid} — ECCM seeker ready")
                            events.append(self.event(tick, "lock_acquired", extra={"target_id": self.fc_target_id}))
                            tgt_ship = world.ships.get(self.fc_target_id)
                            if tgt_ship is not None and tgt_ship.faction != self.faction:
                                src_lbl = self.ship_id.replace("_", " ").title()
                                tgt_ship.add_alert(
                                    tick, "WARNING", "threat_lock_acquired",
                                    f"{src_lbl} acquired weapons lock on {tgt_ship.ship_id.replace('_', ' ').title()} — prepare defences or evade",
                                )
                                events.append(tgt_ship.event(tick, "threat_lock_acquired", extra={"source_id": self.ship_id}))

        # Drain staggered ripple salvo queue
        if self.salvo_queue:
            remaining = []
            aborted = False
            for item in self.salvo_queue:
                if aborted:
                    continue
                if int(item["fire_tick"]) <= tick:
                    fam = str(item.get("ordnance", "torpedo"))
                    if fam == "torpedo":
                        err = self.launch_forward_torpedo(
                            tick, item.get("session"), item.get("seat", "ops"),
                            item.get("target_id"), events, world,
                            lateral_mps=float(item.get("lateral_mps", 0.0)),
                            ignore_cooldown=True,
                            solid_lock=bool(item.get("solid_lock", False)),
                        )
                    else:
                        err = self.launch_ordnance(
                            tick, item.get("session"), item.get("seat", "ops"),
                            item.get("target_id"), events, world,
                            lateral_mps=float(item.get("lateral_mps", 0.0)),
                            ignore_cooldown=True,
                            solid_lock=bool(item.get("solid_lock", False)),
                        )
                    if err:
                        aborted = True
                else:
                    remaining.append(item)
            self.salvo_queue = remaining

    def launch_ripple_salvo(self, tick, session, seat, params, events, world):
        """Launch a staggered 1-4 warhead ripple salvo with lateral dispersion and lock-on verification."""
        if self.docking.latched:
            return "docked_latched"
        raw_count = int(params.get("count", self.fc_salvo_size or 2))
        count = max(1, min(4, raw_count))
        self.fc_salvo_size = count
        spread_ticks = max(4, min(30, int(params.get("spread_ticks", 12))))
        require_lock = bool(params.get("require_lock", True))

        req_ord = str(params.get("ordnance", "auto")).lower()
        if req_ord == "auto":
            if self.systems.ordnance_family in ("missile", "rocket") and self.systems.ordnance_ammo > 0:
                ord_kind = self.systems.ordnance_family
            elif self.systems.torpedo_ammo > 0:
                ord_kind = "torpedo"
            elif self.systems.ordnance_family:
                ord_kind = self.systems.ordnance_family
            else:
                ord_kind = "torpedo"
        else:
            ord_kind = req_ord

        if ord_kind not in ("torpedo", "missile", "rocket"):
            return f"unknown_ordnance_family:{ord_kind}"
        if ord_kind == "torpedo":
            if self.systems.hardpoints.get("torpedo_tubes", 0) < 1 and self.systems.torpedo_ammo_cap == 0:
                return "no_torpedo_tubes"
            avail_ammo = self.systems.torpedo_ammo
            if avail_ammo <= 0:
                return "out_of_torpedoes"
        else:
            if self.systems.ordnance_family != ord_kind:
                return "no_ordnance_pod"
            avail_ammo = self.systems.ordnance_ammo
            if avail_ammo <= 0:
                return "out_of_ordnance"

        tid = params.get("target_id") or self.fc_target_id
        if ord_kind in ("torpedo", "missile"):
            if not self.systems.sensors_online or self.sensors.health <= 0.05:
                return "no_sensor_lock"
            tid = self.resolve_target_id("ALIGN_TARGET", tid, world.primary_target_id(self))
            tr = self.tracks.get(tid) if tid else None
            if tr is None or tr.get("lost") or tr.get("bearing_only"):
                return "target_lost"
            if tr.get("kind") in ("beacon", "berth"):
                return "invalid_torpedo_target" if ord_kind == "torpedo" else "invalid_missile_target"
            if require_lock:
                if self.fc_state == "BROKEN":
                    return "lock_broken"
                if self.fc_target_id != tid or self.fc_state == "IDLE":
                    return "lock_required"
                if self.fc_state != "LOCKED":
                    return "lock_acquiring"

        actual_n = min(count, avail_ammo)
        fan_table = {
            1: (0.0,),
            2: (-16.0, 16.0),
            3: (-22.0, 0.0, 22.0),
            4: (-28.0, -10.0, 10.0, 28.0),
        }
        fan = fan_table[actual_n]
        solid = (self.fc_state == "LOCKED" and self.fc_target_id == tid)

        # Fire round #1 immediately so response and event are synchronous
        if ord_kind == "torpedo":
            err = self.launch_forward_torpedo(
                tick, session, seat, tid, events, world,
                lateral_mps=fan[0], ignore_cooldown=False, solid_lock=solid,
            )
        else:
            err = self.launch_ordnance(
                tick, session, seat, tid, events, world,
                lateral_mps=fan[0], ignore_cooldown=False, solid_lock=solid,
            )
        if err:
            return err

        # Enqueue remaining ripple rounds with lateral fan dispersion
        for idx in range(1, actual_n):
            self.salvo_queue.append({
                "fire_tick": int(tick + idx * spread_ticks),
                "target_id": tid,
                "ordnance": ord_kind,
                "lateral_mps": float(fan[idx]),
                "session": session,
                "seat": seat,
                "solid_lock": bool(solid),
            })
        if actual_n > 1:
            self.add_alert(tick, "INFO", "salvo_ripple", f"Ripple salvo ×{actual_n} {ord_kind.upper()} -> {(tid or 'FWD').upper()}")
        events.append(self.event(tick, "salvo_ripple_queued", session=session, seat=seat, extra={
            "target_id": tid, "count": actual_n, "ordnance": ord_kind, "solid_lock": solid,
        }))
        return None

    def launch_forward_torpedo(self, tick, session, seat, target_id, events, world, *, lateral_mps=0.0, ignore_cooldown=False, solid_lock=None):
        """Eject a guided (or smart retargeting) torpedo cold along hull +X nose toward an active sensor track."""
        if self.docking.latched:
            return "docked_latched"
        if self.systems.hardpoints.get("torpedo_tubes", 0) < 1 and self.systems.torpedo_ammo_cap == 0:
            return "no_torpedo_tubes"
        if self.systems.torpedo_ammo <= 0:
            return "out_of_torpedoes"
        if self.systems.pd_capacitor_mj < 1.5:
            return "capacitor_low"
        if not ignore_cooldown and self.policy.torpedo_cooldown_ticks > 0:
            return "weapon_cycling"
        if not self.systems.sensors_online or self.sensors.health <= 0.05:
            return "no_sensor_lock"
        tid = self.resolve_target_id("ALIGN_TARGET", target_id, world.primary_target_id(self))
        tr = self.tracks.get(tid) if tid else None
        if tr is None or tr.get("lost") or tr.get("bearing_only"):
            return "target_lost"
        if tr.get("kind") in ("beacon", "berth"):
            return "invalid_torpedo_target"
        self.systems.torpedo_ammo -= 1
        self.systems.pd_capacitor_mj -= 1.5
        self.policy.torpedo_cooldown_ticks = 45
        world.salvo_seq += 1
        fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
        side = rotate(self.motion.q, (0.0, 1.0, 0.0))
        vel = add(add(self.motion.velocity, scale(fwd, 45.0)), scale(side, float(lateral_mps)))
        sid = f"torp_{world.salvo_seq}"
        is_smart = self.systems.ordnance_variant == "smart"
        is_solid = (self.fc_state == "LOCKED" and self.fc_target_id == tid) if solid_lock is None else bool(solid_lock)
        is_precision = bool(self.target_subsystem and is_solid)
        base_dmg = 0.65 if is_smart else 0.60
        salvo = {
            "id": sid,
            "kind": "torpedo",
            "variant": "smart" if is_smart else "guided",
            "lock_mode": "solid" if is_solid else "snap",
            "owner_ship": self.ship_id,
            "faction": self.faction,
            "target_id": tid,
            "guided": True,
            "arm_ticks": (8 if is_solid else 12) if is_smart else (10 if is_solid else 15),
            "ttl": 720,
            "damage": round(base_dmg * (PRECISION_DAMAGE_MULT if is_precision else 1.0), 4),
            "pdc_hp": (3 if is_smart else 2) if is_solid else 1,
            "target_subsystem": self.target_subsystem,
            "precision": is_precision,
            "position_m": list(self.motion.position),
            "velocity_mps": list(vel),
            "gravity_bound": bool(world.gravity_sources),
            "active": True,
        }
        if is_smart:
            salvo["max_accel"] = 80.0
            salvo["max_closing"] = 700.0
            salvo["cm_spoof_radius_m"] = 95.0 if is_solid else 110.0
        elif is_solid:
            salvo["cm_spoof_radius_m"] = 150.0
        target_ship = world.ships.get(tid)
        if target_ship is not None and target_ship.ship_id != self.ship_id:
            target_ship.salvos.append(salvo)
            target_ship.add_alert(tick, "WARNING", "incoming_salvo", f"Incoming {'smart ' if is_smart else ''}torpedo from {self.ship_id}")
            events.append(target_ship.event(tick, "incoming_salvo", extra={"salvo_id": sid}))
        else:
            world.outbound_salvos.append(salvo)
        ev_extra = {"salvo_id": sid, "target_id": tid, "lock_mode": salvo["lock_mode"]}
        if is_smart:
            ev_extra["variant"] = "smart"
        events.append(self.event(tick, "torpedo_launched", session=session, seat=seat, extra=ev_extra))
        self.iff_compromised = True
        return None

    def launch_ordnance(self, tick, session, seat, target_id, events, world, *, lateral_mps=0.0, ignore_cooldown=False, solid_lock=None):
        """Fire installed Drydock 3.0 rocket pod, guided missile rack, or smart torpedo bay."""
        if self.docking.latched:
            return "docked_latched"
        fam = self.systems.ordnance_family
        if fam == "torpedo":
            return self.launch_forward_torpedo(
                tick, session, seat, target_id, events, world,
                lateral_mps=lateral_mps, ignore_cooldown=ignore_cooldown, solid_lock=solid_lock,
            )
        if not fam:
            return "no_ordnance_pod"
        if self.subsystems.node("pd_turret").status == "DESTROYED":
            return "weapon_destroyed"
        if self.systems.ordnance_ammo <= 0:
            return "out_of_ordnance"
        if not ignore_cooldown and self.policy.ordnance_cooldown_ticks > 0:
            return "weapon_cycling"

        if fam == "rocket":
            if self.systems.pd_capacitor_mj < 0.8:
                return "capacitor_low"
            self.systems.ordnance_ammo -= 1
            self.systems.pd_capacitor_mj -= 0.8
            self.policy.ordnance_cooldown_ticks = 18
            self.policy.shots_fired += 1
            world.proj_seq += 1
            fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
            side = rotate(self.motion.q, (0.0, 1.0, 0.0))
            vel = add(add(self.motion.velocity, scale(fwd, 850.0)), scale(side, float(lateral_mps) * 0.6))
            rkt_id = f"rkt_{world.proj_seq}"
            world.projectiles.append({
                "id": rkt_id,
                "kind": "rocket",
                "owner_ship": self.ship_id,
                "faction": self.faction,
                "position_m": list(self.motion.position),
                "velocity_mps": list(vel),
                "ttl": 240,
                "damage": 0.34,
                "target_subsystem": self.target_subsystem,
                "active": True,
            })
            self.iff_compromised = True
            events.append(self.event(tick, "rocket_fired", session=session, seat=seat, extra={"rocket_id": rkt_id}))
            return None

        if fam == "missile":
            if self.systems.pd_capacitor_mj < 1.0:
                return "capacitor_low"
            if not self.systems.sensors_online or self.sensors.health <= 0.05:
                return "no_sensor_lock"
            tid = self.resolve_target_id("ALIGN_TARGET", target_id, world.primary_target_id(self))
            tr = self.tracks.get(tid) if tid else None
            if tr is None or tr.get("lost") or tr.get("bearing_only"):
                return "target_lost"
            if tr.get("kind") in ("beacon", "berth"):
                return "invalid_missile_target"
            self.systems.ordnance_ammo -= 1
            self.systems.pd_capacitor_mj -= 1.0
            self.policy.ordnance_cooldown_ticks = 28
            world.salvo_seq += 1
            fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
            side = rotate(self.motion.q, (0.0, 1.0, 0.0))
            vel = add(add(self.motion.velocity, scale(fwd, 95.0)), scale(side, float(lateral_mps)))
            sid = f"msl_{world.salvo_seq}"
            is_solid = (self.fc_state == "LOCKED" and self.fc_target_id == tid) if solid_lock is None else bool(solid_lock)
            is_precision = bool(self.target_subsystem and is_solid)
            salvo = {
                "id": sid,
                "kind": "missile",
                "variant": "guided",
                "lock_mode": "solid" if is_solid else "snap",
                "owner_ship": self.ship_id,
                "faction": self.faction,
                "target_id": tid,
                "guided": True,
                "arm_ticks": 6 if is_solid else 8,
                "ttl": 540,
                "damage": round(0.42 * (PRECISION_DAMAGE_MULT if is_precision else 1.0), 4),
                "max_accel": 90.0,
                "max_closing": 850.0,
                "cm_spoof_radius_m": 140.0 if is_solid else 420.0,
                "pdc_hp": 2 if is_solid else 1,
                "target_subsystem": self.target_subsystem,
                "precision": is_precision,
                "position_m": list(self.motion.position),
                "velocity_mps": list(vel),
                "gravity_bound": bool(world.gravity_sources),
                "active": True,
            }
            target_ship = world.ships.get(tid)
            if target_ship is not None and target_ship.ship_id != self.ship_id:
                target_ship.salvos.append(salvo)
                target_ship.add_alert(tick, "WARNING", "incoming_salvo", f"Incoming interceptor missile from {self.ship_id}")
                events.append(target_ship.event(tick, "incoming_salvo", extra={"salvo_id": sid}))
            else:
                world.outbound_salvos.append(salvo)
            events.append(self.event(tick, "missile_launched", session=session, seat=seat, extra={"salvo_id": sid, "target_id": tid, "lock_mode": salvo["lock_mode"]}))
            self.iff_compromised = True
            return None

        return f"unknown_ordnance_family:{fam}"

    def apply_incoming_hit(self, tick, damage, *, targeted=False, preferred_subsystem=None, label="Salvo impact", events=()):
        """Apply physical damage to this ship's symmetric subsystems cleanly."""
        self.watch_officers.salvo_hold_until_tick = 0
        self.watch_officers.designate_hold_until_tick = 0
        self.player_hit_seq += 1
        hit_key, hit_node = self.subsystems.apply_hit(
            self.player_hit_seq, damage=damage, targeted=targeted, preferred_subsystem=preferred_subsystem,
        )
        if hit_key == "sensors":
            self.sensors.health = max(0.35, self.sensors.health - 0.35)
            self.systems.optics_health = clamp(self.systems.optics_health - 0.25, 0.20, 1.0)
            if "optics_cam" in self.subsystems.nodes:
                self.subsystems.nodes["optics_cam"].health = self.systems.optics_health
                self.subsystems.nodes["optics_cam"].status = self.systems.optics_status()
        elif hit_key == "optics_cam":
            self.systems.optics_health = clamp(float(hit_node["health"]), 0.0, 1.0)
            if self.systems.optics_health < 0.35:
                self.systems.optics_online = False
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
        pen = self.compartments.apply_penetration(hit_key or "cargo_bay", damage, tick=tick)
        if pen["spall_bonus"] > 0.0 and hit_key in self.subsystems.nodes:
            node = self.subsystems.nodes[hit_key]
            spall_dmg = max(0.0, float(damage) * float(pen["spall_bonus"]))
            node.health = clamp(node.health - spall_dmg, 0.0, 1.0)
            node.stress = clamp(node.stress + spall_dmg * 0.5, 0.0, 1.0)
            if node.health <= 0.0:
                node.status = "DESTROYED"
            elif node.health < 0.70:
                node.status = "DEGRADED"
            if hit_key == "optics_cam":
                self.systems.optics_health = clamp(node.health, 0.0, 1.0)
                if self.systems.optics_health < 0.35:
                    self.systems.optics_online = False
            hit_node = node.to_dict()
        atmo_note = "SPALL+FIRE" if pen["pressurized"] else "VAC-CLEAN"
        deck_lbl = str(pen["label"]).upper()
        detail = f"{label}: {hit_key.upper()} ({hit_node['status']}) · {deck_lbl} {atmo_note}" if hit_key else label
        self.add_alert(tick, "CRITICAL", "salvo_impact", detail)
        if isinstance(events, list):
            events.append(self.event(
                tick,
                "salvo_impact",
                extra={
                    "subsystem": hit_key,
                    "compartment": pen["deck"],
                    "pressurized": pen["pressurized"],
                    "spall_bonus": pen["spall_bonus"],
                },
            ))
        return hit_key, hit_node

    def apply_engineering(self, tick, action, params, session, refresh_cb):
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
                if str(params.get("target", "")).lower() in ("optics", "optics_cam", "cameras"):
                    self.subsystems.apply_player_sync(self.systems, self.sensors)
                    if not self.systems.optics_online:
                        self.add_alert(tick, "WARNING", "optics_offline", "Exterior optical array offline — synthetic wireframe fallback active")
            elif action == "bridge_shutter":
                closed = self.systems.set_bridge_shutter(params.get("closed"))
                self.add_alert(
                    tick, "INFO", "bridge_shutter",
                    "Battle-short armor shutters CLOSED — synthetic OLED view engaged" if closed else "Bridge armor shutters OPEN",
                )
            elif action == "cam_wall_mode":
                eff_mode = self.systems.set_cam_wall_mode(params.get("mode"))
                if self.systems.optics_status() in ("OFFLINE", "DESTROYED") and str(params.get("mode", "")).upper() not in ("SYNTH", "WIRE", "SYNTHETIC", "SYNTHETIC_WIRE"):
                    self.add_alert(tick, "WARNING", "optics_fallback", f"Optics {self.systems.optics_status()} — wall held on {eff_mode}")
            elif action == "overdrive":
                self.systems.overdrive = bool(params["enabled"])
            elif action == "eng_policy":
                self.eng_standby.set_policy(params["policy"], "engineering")
            elif action == "field_patch":
                target = str(params["target"]).lower()
                if target not in self.subsystems.nodes:
                    return f"unknown_subsystem:{target}"
                node = self.subsystems.nodes[target]
                if node.health <= 0.0 or node.status == "DESTROYED":
                    return f"subsystem_destroyed:{target}"
                if node.status == "NOMINAL" and node.health >= 0.75:
                    return f"subsystem_already_nominal:{target}"
                self.systems.active_patch = {
                    "target": target,
                    "ticks_left": 90,
                    "total_ticks": 90,
                    "work_left": 90.0,
                }
            elif action == "vent_comp":
                target = str(params["target"]).lower()
                vent = bool(params["vent"])
                ok, code, changed = self.compartments.set_vent(target, vent)
                if not ok:
                    return code
                verb_txt = "Venting" if vent else "Pressurizing"
                self.add_alert(tick, "INFO", "comp_vent", f"{verb_txt} {', '.join(c.upper() for c in changed)}")
            elif action == "hatch_seal":
                target = str(params["target"]).lower()
                sealed = bool(params["sealed"])
                ok, code, changed = self.compartments.set_hatch(target, sealed)
                if not ok:
                    return code
                verb_txt = "Sealed" if sealed else "Opened"
                self.add_alert(tick, "INFO", "comp_hatch", f"{verb_txt} hatch on {', '.join(c.upper() for c in changed)}")
            elif action == "dc_send":
                target = str(params["target"]).lower()
                ok, code = self.compartments.send_dc(target)
                if not ok:
                    return code
                dc_msg = "Recalled damage control team" if target in ("none", "standdown", "recall", "") else f"Dispatched DC team to {target.upper()}"
                self.add_alert(tick, "INFO", "dc_dispatched", dc_msg)
            elif action == "inject_juice":
                ok, code = self.systems.inject_juice()
                if not ok:
                    return code
                if code == "stim_overdose_gloc":
                    self.add_alert(tick, "CRITICAL", "stim_overdose", "STIM OVERDOSE: crew toxicity induced G-LOC!")
                else:
                    self.add_alert(
                        tick,
                        "INFO",
                        "juice_injected",
                        f"G-Juice injected ({self.systems.juice_doses} left, max {self.systems.effective_max_safe_g():.2f}G)",
                    )
            elif action == "winch_spool":
                if self.systems.hardpoints.get("tether_winch", 1) < 1:
                    return "no_tether_winch"
                ok, code = self.tether.set_spool(params.get("mode"))
                if not ok:
                    return code
            else:
                return f"unknown_engineering_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        if action in ("breaker", "bus_split"):
            refresh_cb()
        self.crew_changes.append({"tick": tick, "seat": "engineering", "session": session, "action": action})
        return None

    def apply_ops(self, tick, action, params, session, events, world, refresh_cb):
        ev_out = events if events is not None else []
        try:
            if action == "sensor_mode":
                self.sensors.set_mode(params["mode"])
                refresh_cb()
            elif action == "sensor_ping":
                if not self.systems.sensors_online or self.sensors.health <= 0.05:
                    return "no_sensor_lock"
                if self.sensors.ping_cooldown_ticks > 0:
                    return "ping_cooling"
                if self.systems.pd_capacitor_mj < 1.0:
                    return "capacitor_low"
                self.systems.pd_capacitor_mj -= 1.0
                self.sensors.start_ping(180, 300)
                if hasattr(world, "narrative") and world.narrative is not None:
                    world.narrative.note_ping()
                refresh_cb()
                self.add_alert(tick, "INFO", "sensor_ping", "LIDAR ping emitted (3.0s sweep)")
                ev_out.append(self.event(tick, "sensor_ping", session=session, seat="ops"))
            elif action == "launch_probe":
                if self.systems.probe_ammo <= 0:
                    return "out_of_probes"
                if self.systems.pd_capacitor_mj < PROBE_CAP_COST_MJ:
                    return "capacitor_low"
                active_mine = sum(
                    1 for p in getattr(world, "probes", ())
                    if p.get("active", False) and p.get("owner_ship") == self.ship_id
                )
                if active_mine >= MAX_ACTIVE_PROBES_PER_SHIP:
                    return "probe_limit_reached"
                p_dir = None
                p_label = str(params.get("label", "")).strip()
                raw_dir = params.get("dir_world")
                raw_pt = params.get("point_m")
                flare_id = params.get("flare_id")
                target_id = params.get("target_id")
                if isinstance(raw_dir, (list, tuple)) and len(raw_dir) == 3:
                    p_dir = normalize(tuple(float(c) for c in raw_dir), fallback=None)
                elif isinstance(raw_pt, (list, tuple)) and len(raw_pt) == 3:
                    rel_p = sub(tuple(float(c) for c in raw_pt), self.motion.position)
                    if norm(rel_p) > 1.0:
                        p_dir = normalize(rel_p)
                elif flare_id:
                    for fl in self.sensors.public_flares(tick):
                        if str(fl.get("id", "")) == str(flare_id):
                            bu = fl.get("bearing_unit")
                            if isinstance(bu, (list, tuple)) and len(bu) == 3:
                                p_dir = normalize(tuple(float(c) for c in bu))
                                if not p_label:
                                    p_label = "FLARE"
                            break
                    if p_dir is None:
                        return "unknown_flare"
                elif target_id:
                    tr = self.tracks.get(str(target_id))
                    if tr is not None:
                        if not tr.get("lost") and isinstance(tr.get("position_m"), list) and len(tr["position_m"]) == 3:
                            p_dir = normalize(sub(tuple(float(c) for c in tr["position_m"]), self.motion.position))
                        elif tr.get("bearing_only") and isinstance(tr.get("bearing_unit"), list) and len(tr["bearing_unit"]) == 3:
                            p_dir = normalize(tuple(float(c) for c in tr["bearing_unit"]))
                        elif tr.get("has_last_known") and isinstance(tr.get("last_known_pos_m"), list) and len(tr["last_known_pos_m"]) == 3:
                            p_dir = normalize(sub(tuple(float(c) for c in tr["last_known_pos_m"]), self.motion.position))
                        if p_dir is not None and not p_label:
                            p_label = str(target_id)[:12].upper()
                if p_dir is None:
                    p_dir = normalize(rotate(self.motion.q, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
                self.systems.probe_ammo -= 1
                self.systems.pd_capacitor_mj = max(0.0, self.systems.pd_capacitor_mj - PROBE_CAP_COST_MJ)
                world.probe_seq = int(getattr(world, "probe_seq", 0)) + 1
                pid = f"prb_{world.probe_seq}"
                prb = make_probe(
                    pid, self.ship_id, self.faction,
                    self.motion.position, self.motion.velocity,
                    p_dir, tick,
                    label=p_label or f"PRB-{world.probe_seq}",
                )
                world.probes.append(prb)
                refresh_cb()
                self.add_alert(tick, "INFO", "probe_launched", f"Recon probe {prb['label']} launched ({self.systems.probe_ammo} left)")
                ev_out.append(self.event(tick, "probe_launched", session=session, seat="ops", extra={
                    "probe_id": pid,
                    "label": prb["label"],
                    "dir_world": list(prb["dir_world"]),
                    "position_m": list(prb["position_m"]),
                }))
            elif action == "pulse_probe":
                want_pid = params.get("probe_id")
                candidates = [
                    p for p in getattr(world, "probes", ())
                    if p.get("active", False)
                    and (p.get("owner_ship") == self.ship_id or p.get("faction") == self.faction)
                    and (not want_pid or p.get("id") == str(want_pid))
                ]
                chosen = next((p for p in reversed(candidates) if not p.get("pulse_used", False)), None)
                if chosen is None:
                    return "no_pulse_ready_probe" if candidates else "no_active_probe"
                err_p = trigger_probe_pulse(chosen)
                if err_p:
                    return err_p
                refresh_cb()
                self.add_alert(tick, "INFO", "probe_pulsed", f"Recon probe {chosen['label']} active sweep (5.5 km / 3.0s)")
                ev_out.append(self.event(tick, "probe_pulsed", session=session, seat="ops", extra={
                    "probe_id": chosen["id"],
                    "position_m": list(chosen["position_m"]),
                }))
            elif action == "target_subsystem":
                raw_sub = params.get("subsystem")
                if raw_sub is None or str(raw_sub).lower() in ("", "auto", "none"):
                    self.target_subsystem = None
                else:
                    s_key = str(raw_sub).lower()
                    if s_key not in SUBSYSTEM_KEYS:
                        return f"unknown_subsystem:{s_key}"
                    self.target_subsystem = s_key
                ev_out.append(self.event(tick, "target_subsystem_set", session=session, seat="ops", extra={"subsystem": self.target_subsystem}))
            elif action == "set_policy":
                ok, status = self.policy.set_policy(
                    params["policy"], session, "ops",
                    target_id=params.get("target_id"), tracks=self.tracks,
                )
                if not ok:
                    return status
                if self.policy.policy == "SILENT_COAST" and self.sensors.mode != "PASSIVE":
                    self.sensors.set_mode("PASSIVE")
                    refresh_cb()
            elif action == "fire_forward":
                err_rf = self.fire_forward_railgun(tick, session, "ops", ev_out, world)
                if not err_rf and self.rail_align_request is not None:
                    self.rail_align_request = None
                return err_rf
            elif action == "request_rail_align":
                return self.request_rail_align(tick, session, "ops", params, ev_out, world)
            elif action == "cancel_rail_align":
                self.cancel_rail_align(tick, session, "ops", ev_out, reason="cancelled")
                return None
            elif action == "designate":
                err = self.designate_target(tick, session, "ops", params.get("target_id"), ev_out, world)
                if err:
                    return err
            elif action == "launch_salvo":
                err = self.launch_ripple_salvo(tick, session, "ops", params, ev_out, world)
                if err:
                    return err
            elif action == "launch_torpedo":
                return self.launch_forward_torpedo(tick, session, "ops", params.get("target_id"), ev_out, world)
            elif action == "launch_ordnance":
                return self.launch_ordnance(tick, session, "ops", params.get("target_id"), ev_out, world)
            elif action == "set_pdc_mode":
                mode = self.pdc.set_mode(params["mode"])
                self.add_alert(tick, "INFO", "pdc_mode", f"PDC battery mode -> {mode}")
                ev_out.append(self.event(tick, "pdc_mode_changed", session=session, seat="ops", extra={"pdc_mode": mode}))
            elif action == "pdc_burst":
                if self.policy.policy == "SILENT_COAST":
                    return "silent_coast_hold"
                if not self.pdc.operational_turrets(self.subsystems):
                    return "pdc_offline"
                if self.systems.pd_ammo < 2:
                    return "out_of_ammo"
                if self.systems.pd_capacitor_mj < 1.2:
                    return "capacitor_low"
                self.pdc.request_manual_burst(params.get("target_id"))
                ev_out.append(self.event(tick, "pdc_burst_ordered", session=session, seat="ops", extra={"target_id": params.get("target_id")}))
            elif action == "pdc_priority":
                prio = self.pdc.set_priority_target(params.get("target_id"))
                ev_out.append(self.event(tick, "pdc_priority_set", session=session, seat="ops", extra={"target_id": prio}))
            elif action == "set_jammer":
                self.systems.jammer_enabled = bool(params["enabled"])
                refresh_cb()
                self.add_alert(
                    tick,
                    "INFO",
                    "jammer_toggled",
                    "EM/IR Jammer ACTIVE (1.2 MW)" if self.systems.jammer_enabled else "EM/IR Jammer OFF",
                )
                ev_out.append(self.event(tick, "jammer_changed", session=session, seat="ops", extra={"jammer_enabled": self.systems.jammer_enabled}))
            elif action == "set_iff":
                mode = str(params["mode"]).upper()
                if mode not in VALID_IFF_MODES:
                    return f"unknown_iff_mode:{mode}"
                self.iff_mode = mode
                if params.get("code") is not None:
                    raw_code = str(params["code"]).strip()[:24]
                    if raw_code:
                        self.iff_code = raw_code
                self.iff_compromised = False
                refresh_cb()
                self.add_alert(tick, "INFO", "iff_changed", f"IFF transponder -> {self.iff_mode} ({self.iff_code})")
                ev_out.append(self.event(tick, "iff_changed", session=session, seat="ops", extra={"iff_mode": self.iff_mode, "iff_code": self.iff_code}))
            elif action == "fleet_order":
                target_ship_id = params.get("ship_id")
                order = str(params.get("order", "MANUAL")).upper()
                if order not in ("MANUAL", "ESCORT", "DOCK"):
                    return f"unknown_fleet_order:{order}"
                if not target_ship_id or target_ship_id not in world.ships:
                    return f"unknown_ship:{target_ship_id}"
                ally = world.ships[target_ship_id]
                if ally.ship_id == self.ship_id:
                    return "cannot_order_self"
                if ally.faction != self.faction:
                    return "wrong_faction"
                if ally.pilot.owner is not None and order != "MANUAL":
                    return "wingman_helm_claimed"
                target_id = params.get("target_id") or (self.ship_id if order == "ESCORT" else world.primary_target_id(ally))
                if order != "MANUAL":
                    tr = ally.tracks.get(target_id)
                    if tr is None or tr.get("lost"):
                        return "target_lost"
                if world.comms_delay:
                    world.enqueue_comms(
                        "fleet_order",
                        self.ship_id,
                        ally.ship_id,
                        {"order": order, "target_id": target_id, "session": session},
                        summary=f"ORDER {ally.ship_id.upper()} -> {order}",
                        events=ev_out,
                    )
                else:
                    if order == "MANUAL":
                        ally.fleet_order = "MANUAL"
                        ally.fleet_order_target = None
                        ally.assist.abort("fleet_order_manual")
                    else:
                        mode = "DOCK_ALIGN" if order == "DOCK" else "GOTO_TARGET"
                        ally.fleet_order = order
                        ally.fleet_order_target = target_id
                        ally.assist.engage(mode, target_id, max_ticks=0)
                    ally.add_alert(tick, "INFO", "fleet_order", f"Wingman order {order} -> {ally.fleet_order_target or 'MANUAL'}")
                    ev_out.append(ally.event(tick, "fleet_order_changed", session=session, seat="ops", extra={"order": order, "target_id": ally.fleet_order_target}))
            elif action == "launch_countermeasure":
                if self.systems.cm_ammo <= 0:
                    return "out_of_countermeasures"
                self.systems.cm_ammo -= 1
                world.cm_seq += 1
                lateral = rotate(self.motion.q, (0.0, 1.0, 0.2))
                vel = add(self.motion.velocity, scale(normalize(lateral), 14.0))
                world.countermeasures.append({
                    "id": f"cm_{world.cm_seq}",
                    "owner_ship": self.ship_id,
                    "faction": self.faction,
                    "position_m": list(self.motion.position),
                    "velocity_mps": list(vel),
                    "ttl": 360,
                    "active": True,
                })
            elif action == "deliver_salvage":
                return self.deliver_salvage(tick, session, "ops", ev_out, world)
            else:
                return f"unknown_ops_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        self.crew_changes.append({"tick": tick, "seat": "ops", "session": session, "action": action})
        return None

    def apply_command(self, tick, action, params, session, events, world, refresh_cb):
        ev_out = events if events is not None else []
        try:
            if action == "battle_stations":
                cond = str(params["condition"]).upper()
                if cond not in ("GREEN", "YELLOW", "RED"):
                    return f"unknown_alert_condition:{cond}"
                self.alert_condition = cond
                sev = "CRITICAL" if cond == "RED" else ("WARNING" if cond == "YELLOW" else "INFO")
                self.add_alert(tick, sev, "battle_stations", f"Condition {cond} ordered by Command")
                ev_out.append(self.event(tick, "alert_condition_changed", session=session, seat="command", extra={"alert_condition": cond}))
            elif action == "dc_priority":
                raw = params.get("deck")
                if raw is None or str(raw).lower() in ("", "none", "clear"):
                    self.dc_priority_deck = None
                    self.add_alert(tick, "INFO", "dc_priority", "Command cleared DC deck priority")
                else:
                    dk = str(raw).lower()
                    if dk not in self.compartments.compartments:
                        return f"unknown_deck:{dk}"
                    self.dc_priority_deck = dk
                    self.compartments.send_dc(dk)
                    self.add_alert(tick, "INFO", "dc_priority", f"Command prioritized DC -> {dk.upper()}")
                ev_out.append(self.event(tick, "dc_priority_changed", session=session, seat="command", extra={"deck": self.dc_priority_deck}))
            elif action == "set_iff":
                return self.apply_ops(tick, "set_iff", params, session, ev_out, world, refresh_cb)
            elif action == "hail":
                tgt_id = str(params.get("target_id") or "")
                txt = " ".join(str(params.get("text") or "").split())[:140]
                if not txt:
                    return "empty_hail"
                tgt_ship = world.ships.get(tgt_id)
                if getattr(world, "comms_delay", False) and tgt_id:
                    world.enqueue_comms(
                        "chat" if tgt_ship is not None else "relay_chat",
                        self.ship_id,
                        tgt_id,
                        {"session": session, "seat": "command", "text": f"HAIL: {txt}"},
                        summary=f"HAIL -> {tgt_id.upper()}",
                        events=ev_out,
                    )
                elif tgt_ship is not None and tgt_ship.ship_id != self.ship_id:
                    tgt_ship.chat_seq += 1
                    tgt_ship.chat_log.append({
                        "id": tgt_ship.chat_seq, "tick": tick, "session": session,
                        "seat": "command", "text": f"[HAIL {self.ship_id.upper()}] {txt}",
                    })
                    if len(tgt_ship.chat_log) > 24:
                        tgt_ship.chat_log.pop(0)
                    tgt_ship.add_alert(tick, "INFO", "hail_received", f"Hail from {self.ship_id.upper()}: {txt[:48]}")
                self.chat_seq += 1
                self.chat_log.append({
                    "id": self.chat_seq, "tick": tick, "session": session,
                    "seat": "command", "text": f"HAIL->{tgt_id.upper() or 'ALL'}: {txt}",
                })
                if len(self.chat_log) > 24:
                    self.chat_log.pop(0)
                ev_out.append(self.event(tick, "hail_sent", session=session, seat="command", extra={"target_id": tgt_id, "text": txt}))
            elif action == "override_delegate":
                t_seat = str(params.get("seat", "")).lower()
                enabled = bool(params.get("enabled", False))
                if t_seat not in ("engineering", "ops") or t_seat not in self.pilot.seats:
                    return f"invalid_override_seat:{t_seat}"
                if enabled and self.pilot.seats.get(t_seat) is not None:
                    return "seat_claimed_by_human"
                self.pilot.command_overrides[t_seat] = enabled
                self.add_alert(tick, "INFO", "override_delegate", f"Command {t_seat.upper()} override {'ACTIVE' if enabled else 'RELEASED'}")
                ev_out.append(self.event(tick, "override_delegate_changed", session=session, seat="command", extra={"target_seat": t_seat, "enabled": enabled}))
            elif action == "set_watch_officer":
                st = str(params.get("seat", "")).lower()
                en = bool(params.get("enabled", False))
                doc = params.get("doctrine")
                res = self.watch_officers.configure(st, en, doc)
                ev_out.append(self.event(tick, "watch_officer_changed", session=session, seat="command", extra={
                    "target_seat": st, "enabled": res["enabled"], "doctrine": res["doctrine"],
                }))
            else:
                return f"unknown_command_action:{action}"
        except (KeyError, TypeError, ValueError) as err:
            return str(err)
        self.crew_changes.append({"tick": tick, "seat": "command", "session": session, "action": action})
        return None

    def execute_draft(self, tick, session, draft, events, world, default_target_id, refresh_cb):
        held = self.pilot.held_seats(session)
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
                tid = self.resolve_target_id(mode, item["params"].get("target_id"), default_target_id)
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
            elif kind == "loadout":
                if not self.pilot.can_set_eng_policy(session):
                    return "wrong_seat" if held else "unowned"
                if not self.docking.latched:
                    return "not_docked"
            elif kind == "dock_latch":
                if not self.docking.last_metrics["corridor_ok"]:
                    return "outside_dock_corridor"

        for item in draft["actions"]:
            kind = item["kind"]
            params = item["params"]
            if kind == "engineering":
                err = self.apply_engineering(tick, item["action"], params, session, refresh_cb)
                if err:
                    return err
                events.append(self.event(tick, "engineering_change", session=session, seat="engineering", extra={"action": item["action"]}))
            elif kind == "ops":
                err = self.apply_ops(tick, item["action"], params, session, events, world, refresh_cb)
                if err:
                    return err
                events.append(self.event(tick, "policy_change", session=session, seat="ops", extra={"action": item["action"]}))
            elif kind == "eng_policy":
                seat = "engineering" if self.pilot.seats.get("engineering") == session else "helm"
                pol = self.eng_standby.set_policy(params["policy"], seat)
                events.append(self.event(tick, "eng_policy_changed", session=session, seat=seat, extra={"eng_policy": pol}))
            elif kind == "service":
                seat = "engineering" if self.pilot.seats.get("engineering") == session else "helm"
                try:
                    svc = self.sector.start_service(params["action"], self.docking)
                except ValueError as err:
                    return str(err)
                events.append(self.event(tick, "service_started", session=session, seat=seat, extra={"service": svc["kind"]}))
            elif kind == "cruise_skip":
                has_input = (
                    self.pilot.throttle > 0.0
                    or any(self.pilot.translation)
                    or any(self.pilot.rate)
                    or getattr(self.pilot, "tick_had_manual_input", False)
                )
                res = self.sector.set_cruise_rate(
                    params["rate"], self.systems, self.assist, self.docking,
                    self.salvos, self.tracks, has_input,
                )
                rate_val, deny_reason = res if isinstance(res, tuple) else (res, None)
                if deny_reason:
                    return deny_reason
                events.append(self.event(tick, "cruise_changed", session=session, seat="helm", extra={"cruise_rate": rate_val}))
            elif kind == "cut":
                self.pilot.latch(tick, "cut")
                if self.assist.abort("cut"):
                    events.append(self.event(tick, "assist_aborted", extra={"detail": "cut"}))
                events.append(self.event(tick, "cut", session=session, seat="helm"))
            elif kind == "assist":
                tid = self.resolve_target_id(params["mode"].upper(), params.get("target_id"), default_target_id)
                cd_s = float(params.get("countdown_s") or 0.0)
                cur_fwd = rotate(self.motion.q, (1.0, 0.0, 0.0))
                self.assist.engage(params["mode"], tid, countdown_s=cd_s, current_fwd_world=cur_fwd)
                ev_ex = {"assist_mode": self.assist.mode, "target_id": tid}
                if cd_s > 0.0 and self.assist.mode == "HARD_FLIP_BURN":
                    ev_ex["countdown_s"] = round(cd_s, 2)
                events.append(self.event(tick, "assist_engaged", session=session, seat="helm", extra=ev_ex))
            elif kind == "fire":
                err = self.fire_forward_railgun(tick, session, "helm", events, world)
                if err:
                    return err
            elif kind == "sas":
                self.systems.sas_enabled = bool(params["enabled"])
                events.append(self.event(tick, "sas_changed", session=session, seat="helm", extra={"sas_enabled": self.systems.sas_enabled}))
            elif kind == "dock_latch":
                ok, reason = self.docking.try_latch(self.motion)
                if not ok:
                    return reason
                self.pilot.latch(tick, "docked_latched")
                self.assist.abort("docked_latched")
                events.append(self.event(tick, "docked_latched", session=session, seat="helm"))
            elif kind == "undock":
                ok, reason = self.docking.undock()
                if not ok:
                    return reason
                self.pilot.latch(tick, "cut")
                events.append(self.event(tick, "undocked", session=session, seat="helm"))
            elif kind == "theater_jump":
                err = world.jump_sector(self, params["sector_id"], session, events)
                if err:
                    return err
            elif kind == "loadout":
                seat = "engineering" if self.pilot.seats.get("engineering") == session else "helm"
                err = self.apply_drydock_loadout(params["loadout_id"])
                if err:
                    return err
                events.append(self.event(tick, "loadout_installed", session=session, seat=seat, extra={
                    "loadout_id": self.systems.loadout_id, "dry_mass_kg": self.systems.dry_mass_kg,
                }))
        return None

    def sync_repaired_subsystem(self, target, node, tick=None, world=None):
        """Propagate subsystem repair health back to owning component state (sensors/reactor/rcs/radiators/banks)."""
        if target == "sensors":
            self.sensors.health = node.health
            self.systems.sensors_online = True
            if world is not None and tick is not None:
                self.refresh_tracks(tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources)
        elif target == "radiators":
            self.systems.radiator_health = node.health
        elif target == "rcs_quad":
            self.systems.rcs_health = node.health
        elif target == "reactor":
            self.systems.reactor_health = node.health
            self.systems.hud_bus_online = True
        elif target == "pd_turret":
            self.systems.pd_capacitor_mj = max(self.systems.pd_capacitor_mj, 4.0)
        elif target == "optics_cam":
            self.systems.optics_health = clamp(float(node.health), 0.0, 1.0)
            self.systems.optics_online = True
        elif target in ("drive_a", "drive_b"):
            bkey = target[-1]
            bank = self.systems.banks[bkey]
            if bank.status != "ISOLATED" and not self.systems.thermal_trip and self.systems.drive_temp_k <= self.systems.t_reset_k:
                bank.status = "NOMINAL"

    def _step_field_patch(self, tick, world, events):
        patch = self.systems.active_patch
        if patch is None:
            return
        if self.subsystems.node("reactor").status == "DESTROYED":
            self.systems.active_patch = None
            return
        work_step = self.compartments.engineering_vacuum_penalty()
        work_left = float(patch.get("work_left", patch.get("ticks_left", 0))) - work_step
        patch["work_left"] = max(0.0, work_left)
        patch["ticks_left"] = max(0, int(math.ceil(patch["work_left"])))
        if patch["ticks_left"] > 0:
            return
        target = patch["target"]
        self.systems.active_patch = None
        node = self.subsystems.nodes.get(target)
        if node is None or node.health <= 0.0:
            return
        node.health = min(0.75, max(node.health, 0.75))
        node.stress = clamp(node.stress - 0.35, 0.0, 1.0)
        node.restore()
        self.sync_repaired_subsystem(target, node, tick=tick, world=world)
        self.add_alert(tick, "INFO", "field_patch_complete", f"Field patch stabilized {target.upper()} ({node.status})")
        events.append(self.event(tick, "field_patch_complete", session=self.pilot.seats.get("engineering"), seat="engineering", extra={"target": target, "status": node.status}))

    def _emit_salvage_contract_result(self, tick, contract_res, events, world, *, session=None):
        if not contract_res:
            return
        if len(contract_res) == 3 and contract_res[0] == "salvage_transfer_rejected":
            _, cid, info = contract_res
            self.add_alert(
                tick,
                "WARNING",
                "wrong_receiving_berth",
                f"Transfer rejected at {info['berth_id']} (wrong_receiving_berth) · {info['target_id']} booked for {info['expected_berth']}. Custody: {self.ship_id}.",
            )
            events.append(self.event(tick, "salvage_transfer_rejected", session=session, extra=dict(info, contract_id=cid)))
            return
        ev_name, cid = contract_res
        rcp = self.sector.last_salvage_receipt
        if ev_name == "contract_completed" and isinstance(rcp, dict) and rcp.get("contract_id") == cid:
            reward_txt = f", +{int(rcp['reward_credits'])} cr" if rcp.get("reward_credits") is not None else ""
            self.add_alert(
                tick,
                "INFO",
                "cargo_received",
                f"Cargo {rcp['target_id']} received by {rcp['custodian']} ({rcp['id']}, peak {rcp['peak_load_n']:.0f} N{reward_txt})",
            )
            events.append(self.event(tick, "cargo_received", session=session, extra=dict(rcp)))
        events.append(self.event(tick, ev_name, session=session, extra={"contract_id": cid}))
        if ev_name == "contract_completed" and getattr(world, "sandbox", None) is not None:
            world.sandbox.on_contract_completed(world, self, cid)

    def deliver_salvage(self, tick, session, seat, events, world):
        """Explicitly request salvage custody transfer into the receiving berth collar."""
        cid = self.sector.active_contract_id
        c = self.sector.contracts.get(cid) if cid else None
        if not c or c.get("status") != "ACTIVE" or c.get("kind") not in ("haul_salvage", "gravity_salvage"):
            return "no_active_salvage_contract"
        wreck = world._find_contact(c["target_id"])
        if wreck is None:
            return "missing_salvage_target"
        berths = [bc for bc in world.contacts if bc.get("kind") == "berth"]
        if self.docking.latched and self.docking.berth is not None and self.docking.berth.id != c["dest_berth"]:
            info = {
                "reject_reason": "wrong_receiving_berth",
                "berth_id": self.docking.berth.id,
                "expected_berth": c["dest_berth"],
                "target_id": c["target_id"],
                "custodian": self.ship_id,
            }
            self.sector._last_rejected_berth = info["berth_id"]
            self.sector.last_salvage_rejection = dict(info)
            self._emit_salvage_contract_result(tick, ("salvage_transfer_rejected", cid, info), events, world, session=session)
            return "wrong_receiving_berth"
        if berths:
            nearest_b = min(berths, key=lambda bc: norm(sub(tuple(wreck["position_m"]), tuple(bc["position_m"]))))
            d_near = norm(sub(tuple(wreck["position_m"]), tuple(nearest_b["position_m"])))
            if nearest_b["id"] != c["dest_berth"] and d_near <= 250.0:
                info = {
                    "reject_reason": "wrong_receiving_berth",
                    "berth_id": nearest_b["id"],
                    "expected_berth": c["dest_berth"],
                    "target_id": c["target_id"],
                    "custodian": self.ship_id,
                }
                self.sector._last_rejected_berth = info["berth_id"]
                self.sector.last_salvage_rejection = dict(info)
                self._emit_salvage_contract_result(tick, ("salvage_transfer_rejected", cid, info), events, world, session=session)
                return "wrong_receiving_berth"
        dest = world._find_contact(c["dest_berth"])
        if dest is None:
            return "unknown_receiving_berth"
        d_dest = norm(sub(tuple(wreck["position_m"]), tuple(dest["position_m"])))
        v_rel = norm(sub(tuple(wreck.get("velocity_mps", ZERO)), tuple(dest.get("velocity_mps", ZERO))))
        docked_booked = (
            d_dest <= 250.0 and self.docking.latched and self.docking.berth is not None
            and self.docking.berth.id == c["dest_berth"]
            and self.tether.state == "ATTACHED" and self.tether.target_id == c["target_id"]
        )
        if not docked_booked:
            if d_dest > 120.0:
                return "outside_receiving_collar"
            if v_rel > 1.5:
                return "collar_speed_too_high"
        res = self.sector.evaluate_contracts(
            tick, DT, self.docking, self.tether, world.contacts, self.motion,
            transfer_count=getattr(world, "transfer_completed_count", 0), ship_id=self.ship_id,
        )
        self._emit_salvage_contract_result(tick, res, events, world, session=session)
        return None

    def step_dynamics(self, tick, world, events, alerts_before, *, multi_ship=False):
        """Advance standby, field patch, ops policy, tether, propulsion, Verlet integration, docking, and cruise."""
        done_svc = self.sector.step_service(
            DT, self.docking, self.systems, self.subsystems, self.sensors, compartments=self.compartments,
        )
        if done_svc:
            events.append(self.event(tick, "service_completed", extra={"service": done_svc}))
        self._step_field_patch(tick, world, events)
        was_ping = self.sensors.ping_active_ticks > 0
        self.sensors.step_ping()
        if was_ping and self.sensors.ping_active_ticks == 0:
            self.refresh_tracks(tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources)

        if self.fleet_order != "MANUAL" and self.pilot.owner is not None:
            self.fleet_order = "MANUAL"
            self.fleet_order_target = None
            self.assist.abort("fleet_order_yielded")
            self.add_alert(tick, "INFO", "fleet_order_yielded", "Wingman order yielded to human Helm")
            events.append(self.event(tick, "fleet_order_yielded", session=self.pilot.owner, seat="helm"))

        for sev, code, txt in self.eng_standby.step(tick, self.systems, self.policy.policy):
            self.add_alert(tick, sev, code, txt)
            events.append(self.event(tick, code, extra={"detail": txt}))
        if self.eng_standby.policy != "MANUAL":
            self._refresh_world_tracks(tick, world)

        self._step_fire_control(tick, world, events)
        _, _, _, bore_aligned = forward_boresight(
            self.motion, self.tracks, self.policy.target_id,
            lead_speed=self.systems.railgun_muzzle_mps,
            gravity_sources=world.gravity_sources,
            gimbal_deg=self.systems.weapon_gimbal_deg,
        )
        engage_range = 12000.0 if (multi_ship and self.systems.physics_model == "expanse_v1") else 3200.0
        evade_rcs, pol_events, target_hits = self.policy.step(
            DT, self.motion, self.systems, self.sensors, self.tracks,
            self.salvos, world.countermeasures, bore_aligned=bore_aligned, engage_range_m=engage_range,
            faction=self.faction, pdc_battery=self.pdc,
        )
        hostile_jamming = any(
            tr.get("jammed") for tr in self.tracks.values() if tr.get("hostile") and not tr.get("lost")
        )
        hull_len_m = float(hull_geometry(self.systems.hull_id)["dimensions_m"][0])
        pdc_events, pdc_projectiles = self.pdc.step(
            DT, tick, self.motion, self.systems, self.subsystems, self.policy,
            self.tracks, self.salvos, ship_id=self.ship_id, faction=self.faction,
            seed=self.seed, target_subsystem=self.target_subsystem,
            gravity_sources=world.gravity_sources, projectiles=world.projectiles,
            jammed=hostile_jamming,
            muzzle_offset_m=round(hull_len_m * 0.44, 1),
        )
        if self.policy.policy == "SILENT_COAST":
            if self.systems.physics_model == "expanse_v1" and self.systems.radiator_deployed:
                self.systems.set_radiator_deploy(False)
            self._refresh_world_tracks(tick, world)
        for pe in pol_events:
            events.append(self.event(tick, pe["reason"], extra=pe))
        for pe in pdc_events:
            events.append(self.event(tick, pe["reason"], extra=pe))
            if pe["reason"] == "pdc_strafe":
                self.iff_compromised = True
        for proj in pdc_projectiles:
            world.proj_seq += 1
            proj["id"] = f"pdc_{world.proj_seq}"
            world.projectiles.append(proj)
        for hit in target_hits:
            if hit.get("action") == "fire_forward":
                self.fire_forward_railgun(tick, self.policy.authorizer, "ops", events, world)

        if self.precomputed_tether is not None:
            tether_force_world, tether_ev = self.precomputed_tether
            self.precomputed_tether = None
        else:
            tether_tc = world.find_entity(self.tether.target_id, exclude_ship=self.ship_id) if self.tether.target_id else None
            tether_force_world, tether_ev = self.tether.step(DT, self.motion, tether_tc)
        tether_force_world = add(tether_force_world, self.pending_tether_force)
        self.pending_tether_force = ZERO
        if tether_ev:
            self.add_alert(tick, "WARNING", tether_ev, "Tow tether tension limit exceeded — cable snapped!")
            events.append(self.event(tick, tether_ev, session=self.pilot.owner, seat="helm"))

        drive_avail, rcs_avail, sys_reasons = self.systems.available_limits(DT)
        self.available = drive_avail

        ai_wingman = (
            not self.docking.latched
            and self.pilot.owner is None
            and self.fleet_order != "MANUAL"
            and not self.subsystems.mission_kill()
        )
        ai_helm_watch = (
            not self.docking.latched
            and self.pilot.owner is None
            and self.fleet_order == "MANUAL"
            and self.watch_officers.is_active("helm")
            and not self.subsystems.mission_kill()
        )
        ai_c2_piloted = (
            not self.docking.latched
            and self.pilot.owner is None
            and self.assist.mode != "MANUAL"
            and not self.subsystems.mission_kill()
        )
        ai_rail_slew = (
            not self.docking.latched
            and self.rail_align_request is not None
            and self.rail_align_request.get("mode") == "AUTO_SLEW"
            and self.assist.mode == "ALIGN_TARGET"
            and not self.subsystems.mission_kill()
        )
        ai_piloted = ai_wingman or ai_helm_watch or ai_c2_piloted or ai_rail_slew
        if self.docking.latched:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            self.angular_rate = ZERO
            self.docking.hold_latched_pose(self.motion, DT)
            self.systems.step_after_forces(DT, 0.0, 0.0, accel_g=0.0)
            reasons = ["docked_latched"]
        elif self.pilot.armed or ai_piloted:
            if ai_piloted or self.assist.mode != "MANUAL":
                target_state = self.tracks.get(self.assist.target_id) if self.assist.target_id else None
                arr_rad = 120.0 if (ai_wingman and self.fleet_order == "ESCORT") else float(
                    self.manifest["objective"].get("radius_m", self.manifest["objective"].get("safe_radius_m", 25.0))
                )
                arr_spd = 1.5 if (ai_wingman and self.fleet_order == "ESCORT") else float(
                    self.manifest["objective"].get("speed_mps", self.manifest["objective"].get("safe_speed_mps", 0.5))
                )
                req_throttle, req_trans, req_rate, assist_ev = self.assist.compute(
                    DT, self.motion, self.systems, target_state,
                    arrival_radius=arr_rad,
                    arrival_speed=arr_spd,
                    gravity_sources=world.gravity_sources,
                )
                if self.assist.consume_auto_juice_request():
                    j_ok, j_code = self.systems.inject_juice()
                    if j_ok:
                        self.add_alert(tick, "INFO", "juice_auto_injected", f"Hard flip auto-injected G-Juice ({self.systems.juice_doses} left)")
                        events.append(self.event(tick, "engineering_change", session=self.pilot.owner, seat="helm", extra={"action": "inject_juice", "auto": True, "code": j_code}))
                if assist_ev:
                    events.append(self.event(tick, "assist_fault", session=self.pilot.owner, seat="helm", extra={"detail": assist_ev}))
                    self.add_alert(tick, "WARNING", f"assist_{assist_ev}", f"Assist faulted: {assist_ev}")
                    if ai_wingman:
                        self.fleet_order = "MANUAL"
                        self.fleet_order_target = None
                    elif not ai_helm_watch and assist_ev in ("insufficient_fuel", "thermal_trip", "power_unavailable", "target_lost", "timeout", "no_gravity_source"):
                        self.pilot.latch(tick, assist_ev)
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
                accel_fn = (lambda pos: gravity_accel(pos, world.gravity_sources)) if world.gravity_sources else None
                self.motion.advance_verlet(DT, prop_world, self.systems.mass_kg, body_torque, accel_fn=accel_fn)
                self.angular_rate = self.motion.omega_body
                self.systems.step_after_forces(DT, self.delivered, rcs_actual, rcs_rot_norm=rot_actual, accel_g=accel_g, g_stress_scale=self._bal(world, "g_stress_scale"))
            else:
                from .assist import MAX_HARD_FLIP_RATE_RAD_S
                k_rate_scale = MAX_HARD_FLIP_RATE_RAD_S if self.assist.mode == "HARD_FLIP_BURN" else (math.pi / 6.0)
                self.angular_rate = scale(req_rate, k_rate_scale)
                total_body = add(body_prop, rotate_inv(self.motion.q, tether_force_world)) if tether_force_world != ZERO else body_prop
                self.motion.advance(DT, total_body, self.systems.mass_kg, self.angular_rate)
                self.systems.step_after_forces(DT, self.delivered, rcs_actual, accel_g=accel_g, g_stress_scale=self._bal(world, "g_stress_scale"))

            reasons = list(sys_reasons)
            if (
                self.delivered < self.requested
                and "cap" not in reasons
                and "thermal_derate" not in reasons
                and "power_limited" not in reasons
                and "bank_limited" not in reasons
                and "drive_exhausted" not in reasons
                and "g_loc" not in reasons
            ):
                reasons.append("cap")
        else:
            self.requested = 0.0
            self.delivered = 0.0
            self.rcs_requested = ZERO
            self.rcs_force = ZERO
            accel_g = norm(tether_force_world) / (max(1.0, self.systems.mass_kg) * 9.80665)
            if self.systems.physics_model == "expanse_v1":
                accel_fn = (lambda pos: gravity_accel(pos, world.gravity_sources)) if world.gravity_sources else None
                self.motion.advance_verlet(DT, tether_force_world, self.systems.mass_kg, ZERO, accel_fn=accel_fn)
                self.angular_rate = self.motion.omega_body
            else:
                self.angular_rate = ZERO
                body_tether = rotate_inv(self.motion.q, tether_force_world) if tether_force_world != ZERO else ZERO
                self.motion.advance(DT, body_tether, self.systems.mass_kg, ZERO)
            self.systems.step_after_forces(DT, 0.0, 0.0, accel_g=accel_g, g_stress_scale=self._bal(world, "g_stress_scale"))
            reasons = [self.pilot.reason] if self.pilot.reason else []
            for r in sys_reasons:
                if r not in reasons:
                    reasons.append(r)

        self._step_rail_align(tick, events, world)
        comp_summary = self.compartments.step(DT, self.subsystems, self.systems)
        if comp_summary["fire_count"] > 0 and "comp_fire" not in reasons:
            reasons.append("comp_fire")
        if comp_summary["breach_count"] > 0 and "hull_breach" not in reasons:
            reasons.append("hull_breach")
        if self.pdc.blind_arc_active and "pdc_blind_arc" not in reasons:
            reasons.append("pdc_blind_arc")

        impact_ev = self.docking.evaluate(self.motion)
        if impact_ev:
            self.add_alert(tick, "WARNING", impact_ev, "Collar approach speed exceeded safe capture limit")
            events.append(self.event(tick, impact_ev, session=self.pilot.owner, seat="helm"))

        if world.gravity_sources and not self.docking.latched:
            for src in world.gravity_sources:
                if src.mu <= 0.0 or src.radius_m <= 0.0:
                    continue
                r_vec = sub(self.motion.position, src.position_m)
                r = norm(r_vec)
                if r <= src.radius_m:
                    r_hat = normalize(r_vec, fallback=(1.0, 0.0, 0.0))
                    self.motion.position = add(src.position_m, scale(r_hat, src.radius_m + 1.0))
                    v_rad = dot(sub(self.motion.velocity, src.velocity_mps), r_hat)
                    if v_rad < 0.0:
                        self.motion.velocity = sub(self.motion.velocity, scale(r_hat, 1.15 * v_rad))
                    self.pilot.latch(tick, "gravity_impact")
                    self.assist.abort("gravity_impact")
                    self.apply_incoming_hit(tick, 0.40, targeted=False, label=f"Surface impact ({src.id})", events=events)
                    self.add_alert(tick, "CRITICAL", "gravity_impact", f"Surface collision with {src.id}")
                    events.append(self.event(tick, "gravity_impact", session=self.pilot.owner, seat="helm", extra={"body_id": src.id}))
                elif r <= src.radius_m * 1.25:
                    self.add_alert(tick, "WARNING", "gravity_proximity", f"Low altitude proximity: {src.id}")

        if self.systems.g_loc_active:
            self.available = min(self.available, 0.25)
            if not self.docking.latched and "g_loc" not in reasons:
                reasons.append("g_loc")
        elif "g_loc" in reasons:
            reasons.remove("g_loc")
            self.available, _, _ = self.systems.available_limits(DT)

        for r in reasons:
            if r not in self.reasons and r in ("drive_exhausted", "rcs_exhausted", "thermal_trip", "thermal_derate", "power_limited", "cap", "g_loc"):
                events.append(self.event(tick, r, session=self.pilot.owner))
        if self.systems.g_loc_active:
            self.add_alert(tick, "CRITICAL", "g_loc", "Crew G-LOC: main drive throttled for recovery")
        elif self.systems.crew_stress >= 0.75:
            self.add_alert(tick, "WARNING", "g_stress_high", f"High-G crew stress {self.systems.crew_stress * 100:.0f}% — trim burn")
        self.reasons = reasons

        contract_res = self.sector.evaluate_contracts(
            tick, DT, self.docking, self.tether, world.contacts, self.motion,
            transfer_count=getattr(world, "transfer_completed_count", 0), ship_id=self.ship_id,
        )
        self._emit_salvage_contract_result(tick, contract_res, events, world, session=self.pilot.owner)

        new_alerts = (
            (len(self.alerts) > alerts_before)
            or any(
                e.get("ship_id") == self.ship_id and e["reason"] in (
                    "incoming_salvo", "thermal_spike", "heat_soak_warning",
                    "tether_snapped", "expired", "cut", "disconnect", "backlog", "manual_takeover",
                )
                for e in events
            )
        )
        has_input = (
            self.pilot.throttle > 0.0
            or any(self.pilot.translation)
            or any(self.pilot.rate)
            or getattr(self.pilot, "tick_had_manual_input", False)
        )
        drop_reason = self.sector.maybe_drop_cruise(
            self.systems, self.assist, self.docking, self.salvos, self.tracks, has_input, new_alerts=new_alerts,
        )
        if drop_reason:
            events.append(self.event(tick, "cruise_changed", extra={"cruise_rate": 1, "detail": drop_reason}))

    def _iter_visible_projectiles(self, projectiles, limit=24):
        max_vis = max(6500.0, 4500.0 * (3.0 if self.sensors.mode == "ACTIVE" else 1.0) * max(0.2, self.sensors.health))
        vis = []
        for p in projectiles:
            if not p.get("active", True):
                continue
            d_sq = norm(sub(tuple(p["position_m"]), self.motion.position))
            if p.get("owner_ship") == self.ship_id or (self.systems.sensors_online and d_sq <= max_vis):
                vis.append((d_sq, p))
        if len(vis) > limit:
            vis.sort(key=lambda item: item[0])
            vis = vis[:limit]
        return [item[1] for item in vis]

    def _visible_projectiles(self, projectiles):
        return [[round(float(x), 1) for x in p["position_m"]] for p in self._iter_visible_projectiles(projectiles)]

    def _visible_projectile_kinds(self, projectiles):
        return [str(p.get("kind", "slug")) for p in self._iter_visible_projectiles(projectiles)]

    def _visible_projectile_dirs(self, projectiles):
        out = []
        for p in self._iter_visible_projectiles(projectiles):
            d = normalize(tuple(p.get("velocity_mps") or (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
            out.append([round(float(x), 2) for x in d])
        return out

    def _visible_cms(self, countermeasures):
        max_vis = max(4500.0, 4500.0 * (3.0 if self.sensors.mode == "ACTIVE" else 1.0) * max(0.2, self.sensors.health))
        out = []
        for cm in countermeasures:
            if not cm.get("active", True):
                continue
            if cm.get("owner_ship") == self.ship_id or (self.systems.sensors_online and norm(sub(tuple(cm["position_m"]), self.motion.position)) <= max_vis):
                out.append([round(float(x), 1) for x in cm["position_m"]])
                if len(out) >= 16:
                    break
        return out

    def _iter_visible_salvos(self, world, limit=16):
        max_vis = max(6500.0, 4500.0 * (3.0 if self.sensors.mode == "ACTIVE" else 1.0) * max(0.2, self.sensors.health))
        # Incoming threats to this ship come first so indices match threats[] ordering.
        vis = [s for s in self.salvos if s.get("active", True)]
        if len(vis) >= limit:
            return vis[:limit]
        for other_id, other_ship in getattr(world, "ships", {}).items():
            if other_id == self.ship_id:
                continue
            for s in other_ship.salvos:
                if not s.get("active", True):
                    continue
                if s.get("owner_ship") == self.ship_id or (self.systems.sensors_online and norm(sub(tuple(s["position_m"]), self.motion.position)) <= max_vis):
                    vis.append(s)
                    if len(vis) >= limit:
                        return vis
        for s in world.outbound_salvos:
            if not s.get("active", True):
                continue
            if s.get("owner_ship") == self.ship_id or (self.systems.sensors_online and norm(sub(tuple(s["position_m"]), self.motion.position)) <= max_vis):
                vis.append(s)
                if len(vis) >= limit:
                    return vis
        return vis

    def _visible_salvos(self, world):
        return [[round(float(x), 1) for x in s["position_m"]] for s in self._iter_visible_salvos(world)]

    def _visible_salvo_dirs(self, world):
        out = []
        for s in self._iter_visible_salvos(world):
            d = normalize(tuple(s.get("velocity_mps") or (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
            out.append([round(float(x), 2) for x in d])
        return out

    def _incoming_threats(self):
        """Return FoW-safe incoming threat feed with range, closing speed, TTI, and PDC readiness."""
        if not self.salvos:
            return []
        op_turrets = self.pdc.operational_turrets(self.subsystems)
        out = []
        for s in self.salvos:
            if not s.get("active", True):
                continue
            spos = tuple(s["position_m"])
            svel = tuple(s.get("velocity_mps", ZERO))
            rel = sub(spos, self.motion.position)
            rng = norm(rel)
            rel_v = sub(self.motion.velocity, svel)
            closing = dot(rel_v, normalize(rel, fallback=(1.0, 0.0, 0.0))) if rng > 0.01 else 0.0
            tti_s = round(rng / closing, 1) if closing > 1.0 else None
            bearing_deg = round((math.degrees(math.atan2(rel[1], rel[0])) + 360.0) % 360.0, 1)
            dir_body = normalize(rotate_inv(self.motion.q, rel), fallback=(1.0, 0.0, 0.0))
            in_arc = any(self.pdc.in_arc(t, dir_body) for t in op_turrets)
            if not op_turrets:
                pdc_state = "OFFLINE"
            elif self.policy.policy == "SILENT_COAST":
                pdc_state = "SILENT_HOLD"
            elif self.pdc.mode == "HOLD":
                pdc_state = "PDC_HOLD"
            elif self.policy.policy not in ("DEFEND_POINT", "ENGAGE_AUTHORIZED"):
                pdc_state = "ROE_STANDBY"
            elif self.systems.pd_ammo <= 0:
                pdc_state = "DRY"
            elif self.systems.pd_capacitor_mj < 2.0:
                pdc_state = "LOW_CAP"
            elif not in_arc:
                pdc_state = "BLIND_ARC"
            else:
                pdc_state = "ENGAGING" if rng <= 900.0 else "TRACKING"
            out.append({
                "id": str(s.get("id", "salvo")),
                "kind": str(s.get("kind", "torpedo" if s.get("guided") else "salvo")),
                "range_m": round(rng, 1),
                "closing_mps": round(closing, 1),
                "tti_s": tti_s,
                "bearing_deg": bearing_deg,
                "position_m": [round(float(x), 1) for x in spos],
                "in_pdc_range": rng <= 900.0,
                "pdc_state": pdc_state,
                "pdc_hp": int(s.get("pdc_hp", 1)),
                "pdc_prob": self.pdc.compute_intercept_prob(
                    self.motion,
                    s,
                    jammed=any(tr.get("jammed") for tr in self.tracks.values() if tr.get("hostile") and not tr.get("lost")),
                ),
                "priority": str(s.get("id", "")) == str(self.pdc.priority_target_id or ""),
            })
        out.sort(key=lambda item: (0 if item["priority"] else 1, item["range_m"]))
        return out

    def snapshot_dict(self, world):
        """Return strictly Fog-of-War scoped snapshot containing ONLY this ship's internals + tracks."""
        primary_id = world.primary_target_id(self)
        c = world.find_entity(primary_id, exclude_ship=self.ship_id)
        if c:
            tr = self.tracks.get(primary_id)
            if tr and not tr.get("lost"):
                t_pos = tuple(tr["position_m"])
                t_vel = tuple(tr["velocity_mps"])
            elif tr and tr.get("lost"):
                t_pos = tuple(tr["position_m"]) if tr.get("position_m") is not None else self.motion.position
                t_vel = ZERO
            else:
                t_pos = tuple(c["position_m"])
                t_vel = tuple(c.get("velocity_mps", ZERO))
        else:
            t_pos = ZERO
            t_vel = ZERO
        distance, speed, closing = self.motion.relative(t_pos, t_vel)
        hdg_deg, pit_deg, rol_deg = attitude_euler_deg(self.motion.q)
        p = self.pilot
        self.subsystems.apply_player_sync(self.systems, self.sensors)
        prefer_bore_tid = (self.rail_align_request or {}).get("target_id") or self.fc_target_id or self.policy.target_id
        bore_sol = forward_boresight_solution(
            self.motion, self.tracks, prefer_bore_tid,
            lead_speed=self.systems.railgun_muzzle_mps,
            gravity_sources=world.gravity_sources, gimbal_deg=self.systems.weapon_gimbal_deg,
        )
        bore_tid = bore_sol["target_id"] if bore_sol else None
        bore_err_deg = bore_sol["err_deg"] if bore_sol else None
        bore_aligned = bool(bore_sol["aligned"]) if bore_sol else False
        nav_guidance = compute_nav_guidance(
            self.motion,
            self.systems,
            t_pos,
            t_vel,
            self.tracks,
            delivered=self.delivered,
            docked=bool(self.docking.latched),
            dt=DT,
            target_id=primary_id,
        )
        snap = {
            "v": VERSION_V2,
            "type": "snapshot",
            "epoch": world.epoch,
            "tick": world.tick,
            "revision": world.tick,
            "sim_time_s": world.tick * DT,
            "fixture": world.fixture,
            "seed": world.seed,
            "ship_id": self.ship_id,
            "faction": self.faction,
            "fleet_ids": list(world.ships.keys()),
            "position_m": list(self.motion.position),
            "velocity_mps": list(self.motion.velocity),
            "q": list(self.motion.q),
            "heading_deg": round(hdg_deg, 2),
            "pitch_deg": round(pit_deg, 2),
            "roll_deg": round(rol_deg, 2),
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
            "finished": world.finished,
            "outcome": world.outcome,
            "debrief": world.debrief,
            "alerts": list(self.alerts),
            "sensor_mode": self.sensors.mode,
            "sensor_health": self.sensors.health,
            "sensor_ping_ticks": self.sensors.ping_active_ticks,
            "sensor_ping_cooldown_ticks": self.sensors.ping_cooldown_ticks,
            "unmasked_ids": sorted(self.sensors.unmasked_ids),
            "target_subsystem": self.target_subsystem,
            "iff_mode": self.iff_mode,
            "iff_code": self.iff_code,
            "iff_compromised": self.iff_compromised,
            "pdc": self.pdc.export_state(),
            "ir_signature_kw": self.systems.ir_signature_kw(self.delivered) + (22.0 if self.sensors.ping_active_ticks > 0 else 0.0),
            "tracks": self.tracks,
            "salvos": self._visible_salvos(world),
            "projectiles": self._visible_projectiles(world.projectiles),
            "projectile_kinds": self._visible_projectile_kinds(world.projectiles),
            "boresight_target_id": bore_tid,
            "boresight_err_deg": bore_err_deg,
            "boresight_aligned": bore_aligned,
            "nav_guidance": nav_guidance,
            "cic_pins": [dict(cp) for cp in self.cic_pins],
            "countermeasures": self._visible_cms(world.countermeasures),
            "subsystems": self.subsystems.snapshot_dict(),
            "compartments": self.compartments.snapshot_dict(),
            "chat_log": list(self.chat_log),
            "draft_plan": self.last_draft,
            "draft_plans": dict(self.draft_plans),
            "gravity_sources": [g.to_dict() for g in world.gravity_sources],
            "berth_ids": list(self.sector.berth_ids),
            "inertia_diag_kg_m2": [round(float(x), 2) for x in self.motion.inertia_diag],
            "theater_enabled": bool(getattr(world, "theater_enabled", False)),
            "sector_id": str(getattr(world, "sector_id", world.fixture)),
            "sector_title": str(getattr(world, "sector_title", world.manifest.get("title", world.fixture))),
            "sector_jumps": int(getattr(world, "sector_jumps", 0)),
            "transit_gates": world.transit_gates_for(self) if hasattr(world, "transit_gates_for") else [],
            "fleet_order": self.fleet_order,
            "fleet_order_target": self.fleet_order_target,
            "alert_condition": self.alert_condition,
            "dc_priority_deck": self.dc_priority_deck,
            "command_overrides": dict(self.pilot.command_overrides),
            "watch_officers": self.watch_officers.snapshot_dict(self.pilot.seats),
            "squadron_state": world.squadron_state_for(self.faction, None) if hasattr(world, "squadron_state_for") else {"ships": [], "ready_count": 0, "you_ready": False},
            "transfer_manifold": world.transfer_manifold_for(self.ship_id) if hasattr(world, "transfer_manifold_for") else {"connected_ship": None, "active": None},
            "comms_delay": bool(world.comms_delay),
            "pending_comms": world.visible_comms_for(self.ship_id),
        }
        threats = self._incoming_threats()
        if threats:
            snap["threats"] = threats
        flares = self.sensors.public_flares(world.tick)
        if flares:
            snap["thermal_flares"] = flares
        pub_probes = public_probes_for_ship(getattr(world, "probes", ()), self.ship_id, self.faction)
        if pub_probes:
            snap["probes"] = pub_probes
        if self.rail_align_request is not None:
            rar = self.rail_align_request
            snap["rail_align_request"] = {
                "target_id": rar["target_id"],
                "subsystem": rar.get("subsystem"),
                "mode": rar["mode"],
                "auto_fire": bool(rar.get("auto_fire", False)),
                "requester_seat": rar.get("requester_seat", "ops"),
                "ttl_s": round(max(0.0, float(int(rar["expires_tick"]) - int(world.tick)) / 60.0), 1),
            }
        cov = self.sensors.sensor_coverage
        if cov and (
            flares
            or cov.get("eff", 1.0) < 0.99
            or cov.get("ping_active")
            or self.sensors.mode != "PASSIVE"
            or world.manifest.get("sensor_config")
        ):
            snap["sensor_coverage"] = dict(cov)
        proj_dirs = self._visible_projectile_dirs(world.projectiles)
        if proj_dirs:
            snap["projectile_dirs"] = proj_dirs
        salvo_dirs = self._visible_salvo_dirs(world)
        if salvo_dirs:
            snap["salvo_dirs"] = salvo_dirs
        if self.fc_target_id is not None or self.fc_state != "IDLE" or self.salvo_queue:
            snap["fire_control"] = {
                "target_id": self.fc_target_id,
                "state": self.fc_state,
                "progress": round(float(self.fc_progress), 3),
                "break_reason": self.fc_break_reason,
                "salvo_size": int(self.fc_salvo_size),
                "queued_count": len(self.salvo_queue),
                "eccm_ready": self.fc_state == "LOCKED",
            }
        if bore_sol is not None and bore_sol.get("lead_pos_m") is not None:
            btr = self.tracks.get(bore_tid, {})
            if btr.get("hostile") or self.fc_target_id == bore_tid:
                snap["boresight_precision"] = bool(bore_sol.get("precision", False))
                snap["boresight_lead_pos_m"] = bore_sol["lead_pos_m"]
                snap["boresight_tof_s"] = bore_sol["tof_s"]
        if p.handoff_offers:
            snap["handoff_offers"] = {
                seat: {"from": pair[0], "to": pair[1]}
                for seat, pair in p.handoff_offers.items()
            }
        if hasattr(world, "fleet_c2"):
            snap.update(world.fleet_c2.snapshot_for(self, world))
        if hasattr(world, "narrative") and world.narrative is not None:
            snap.update(world.narrative.snapshot_for(self))
        if getattr(world, "sandbox", None) is not None:
            snap.update(world.sandbox.snapshot_dict())
        if getattr(world, "operation", None) is not None:
            snap["tactical"] = world.operation.snapshot(world, self)
        if hasattr(world, "difficulty"):
            snap["difficulty"] = str(world.difficulty)
        snap.update(self.systems.snapshot_dict())
        if self.systems.visual_model:
            snap["hull_geometry"] = hull_geometry(self.systems.hull_id)
        snap.update(self.pdc.snapshot_dict())
        snap.update(self.assist.snapshot_dict())
        snap.update(self.docking.snapshot_dict())
        snap.update(self.tether.snapshot_dict())
        snap.update(self.policy.snapshot_dict())
        snap.update(self.eng_standby.snapshot_dict())
        snap.update(self.sector.snapshot_dict())
        if getattr(world, "shakedown", None) is not None:
            snap["shakedown"] = world.shakedown.snapshot_dict(snap)
        if hasattr(world, "mission_brief") and getattr(world, "sandbox", None) is None and getattr(world, "operation", None) is None:
            snap["mission_status"] = build_mission_status(
                world,
                self,
                world.mission_brief(),
                nav_guidance=nav_guidance,
                distance_m=distance,
                closing_mps=closing,
                threats=threats,
            )
        return snap

    def apply_drydock_loadout(self, loadout_id: str, *, require_docked: bool = True) -> str | None:
        """Install a declarative drydock loadout module preset, updating mass, inertia, and caps cleanly."""
        if require_docked and (not self.docking.latched or self.docking.berth is None):
            return "not_docked"
        try:
            eff = apply_loadout_to_hull(self.base_hull, loadout_id)
        except ValueError as err:
            return str(err)
        prev_family = self.systems.ordnance_family
        self.systems.loadout_id = str(eff["loadout_id"])
        self.systems.dry_mass_kg = float(eff["dry_mass_kg"])
        self.motion.inertia_diag = tuple(float(x) for x in eff["inertia_diag_kg_m2"])
        self.systems.main_fuel_cap_kg = float(eff["main_fuel_cap_kg"])
        self.systems.rcs_fuel_cap_kg = float(eff["rcs_fuel_cap_kg"])
        self.systems.cargo_cap_kg = float(eff.get("cargo_cap_kg", 200.0))
        self.systems.railgun_ammo_cap = int(eff.get("railgun_ammo_cap", 0))
        self.systems.torpedo_ammo_cap = int(eff.get("torpedo_ammo_cap", 0))
        self.systems.cm_ammo_cap = int(eff["hardpoints"].get("cm_racks", self.systems.cm_ammo_cap))
        self.systems.hardpoints = dict(eff["hardpoints"])
        self.systems.avionics_mw = float(eff.get("avionics_mw", 0.5))
        self.systems.jammer_mw = float(eff.get("jammer_mw", 1.2))
        self.systems.railgun_damage = float(eff.get("railgun_damage", 0.65))
        self.systems.railgun_recoil_ns = float(eff.get("railgun_recoil_ns", 180.0))
        self.systems.weapon_mount = str(eff.get("weapon_mount", "FIXED_FORWARD"))
        self.systems.weapon_gimbal_deg = float(eff.get("weapon_gimbal_deg", 0.0))
        self.systems.ordnance_family = str(eff.get("ordnance_family", ""))
        self.systems.ordnance_variant = str(eff.get("ordnance_variant", ""))
        self.systems.ordnance_ammo_cap = int(eff.get("ordnance_ammo_cap", 0))
        self.systems.cabin_class = str(eff.get("cabin_class", self.systems.cabin_class))
        self.systems.signature_multiplier = float(eff.get("signature_multiplier", 1.0))
        self.systems.sensor_range_multiplier = float(eff.get("sensor_range_multiplier", 1.0))
        self.systems.mining_yield_multiplier = float(eff.get("mining_yield_multiplier", 1.0))
        pd_t_eff = int(eff.get("hardpoints", {}).get("pd_turrets", 0))
        base_pd_cap = 18.0 if pd_t_eff >= 4 else 12.0
        if "railgun_cap_draw_mj" in eff:
            base_pd_cap = max(base_pd_cap, round(float(eff["railgun_cap_draw_mj"]) * 1.5, 1))
        if self.systems.mining_yield_multiplier > 1.05:
            base_pd_cap = max(base_pd_cap, round(12.0 * self.systems.mining_yield_multiplier * 0.65, 1))
        self.systems.pd_capacitor_max_mj = base_pd_cap
        self.systems.pd_capacitor_mj = min(self.systems.pd_capacitor_mj, self.systems.pd_capacitor_max_mj)
        if "probe_ammo_cap" in eff:
            self.systems.probe_ammo_cap = int(eff["probe_ammo_cap"])
            self.systems.probe_ammo = min(self.systems.probe_ammo, self.systems.probe_ammo_cap)
        if "heatsink_max_k" in eff:
            self.systems.heatsink_max_k = float(eff["heatsink_max_k"])
        # Clamp existing consumables to new caps cleanly without granting free refills.
        self.systems.main_fuel_kg = min(self.systems.main_fuel_kg, self.systems.main_fuel_cap_kg)
        self.systems.rcs_fuel_kg = min(self.systems.rcs_fuel_kg, self.systems.rcs_fuel_cap_kg)
        self.systems.cargo_kg = min(self.systems.cargo_kg, self.systems.cargo_cap_kg)
        self.systems.railgun_ammo = min(self.systems.railgun_ammo, self.systems.railgun_ammo_cap)
        self.systems.torpedo_ammo = min(self.systems.torpedo_ammo, self.systems.torpedo_ammo_cap)
        self.systems.cm_ammo = min(self.systems.cm_ammo, self.systems.cm_ammo_cap)
        if self.systems.ordnance_family != prev_family:
            self.systems.ordnance_ammo = 0
        else:
            self.systems.ordnance_ammo = min(self.systems.ordnance_ammo, self.systems.ordnance_ammo_cap)
        return None

    def export_state(self, *, continuous=False):
        data = {
            "ship_id": self.ship_id,
            "hull_id": self.systems.hull_id,
            "loadout_id": self.systems.loadout_id,
            "cargo_kg": self.systems.cargo_kg,
            "position_m": list(self.motion.position),
            "velocity_mps": list(self.motion.velocity),
            "q": list(self.motion.q),
            "omega_body": list(self.motion.omega_body),
            "main_fuel_kg": self.systems.main_fuel_kg,
            "rcs_fuel_kg": self.systems.rcs_fuel_kg,
            "unlimited_rcs": bool(self.systems.unlimited_rcs),
            "drive_temp_k": self.systems.drive_temp_k,
            "heatsink_temp_k": self.systems.heatsink_temp_k,
            "thermal_trip": self.systems.thermal_trip,
            "radiator_deployed": self.systems.radiator_deployed,
            "radiator_mode": self.systems.radiator_mode,
            "reactor_cap": self.systems.reactor_cap,
            "reactor_health": self.systems.reactor_health,
            "radiator_health": self.systems.radiator_health,
            "rcs_health": self.systems.rcs_health,
            "hud_bus_online": self.systems.hud_bus_online,
            "sensors_online": self.systems.sensors_online,
            "optics_online": self.systems.optics_online,
            "optics_health": self.systems.optics_health,
            "bridge_shutter_closed": self.systems.bridge_shutter_closed,
            "cam_wall_mode": self.systems.cam_wall_mode,
            "jammer_enabled": self.systems.jammer_enabled,
            "sas_enabled": self.systems.sas_enabled,
            "overdrive": self.systems.overdrive,
            "bus_split": dict(self.systems.bus_split),
            "pd_ammo": self.systems.pd_ammo,
            "pd_capacitor_mj": self.systems.pd_capacitor_mj,
            "railgun_ammo": self.systems.railgun_ammo,
            "torpedo_ammo": self.systems.torpedo_ammo,
            "ordnance_ammo": int(self.systems.ordnance_ammo),
            "cm_ammo": self.systems.cm_ammo,
            "probe_ammo": int(self.systems.probe_ammo),
            "spare_parts": int(self.systems.spare_parts),
            "sensors_health": self.sensors.health,
            "sensor_mode": self.sensors.mode,
            "sensor_ping_ticks": self.sensors.ping_active_ticks,
            "sensor_ping_cooldown_ticks": self.sensors.ping_cooldown_ticks,
            "unmasked_ids": sorted(self.sensors.unmasked_ids),
            "sensors_state": self.sensors.export_state(),
            "target_subsystem": self.target_subsystem,
            "fc_target_id": self.fc_target_id,
            "fc_state": self.fc_state,
            "fc_progress": float(self.fc_progress),
            "fc_break_reason": self.fc_break_reason,
            "fc_broken_ticks": int(self.fc_broken_ticks),
            "fc_salvo_size": int(self.fc_salvo_size),
            "salvo_queue": [dict(item) for item in self.salvo_queue],
            "rail_align_request": dict(self.rail_align_request) if self.rail_align_request else None,
            "iff_mode": self.iff_mode,
            "iff_code": self.iff_code,
            "iff_compromised": self.iff_compromised,
            "pdc": self.pdc.export_state(),
            "banks": {k: b.status for k, b in self.systems.banks.items()},
            "subsystems": {k: {"health": n.health, "status": n.status} for k, n in self.subsystems.nodes.items()},
            "compartments": self.compartments.export_state(),
            "active_berth_id": self.docking.berth.id if self.docking.berth else None,
            "dock_latched": self.docking.latched,
            "dock_latched_offset_m": list(self.docking.latched_offset_m) if self.docking.latched_offset_m is not None else None,
            "crew_stress": self.systems.crew_stress,
            "credits": int(self.sector.credits),
            "g_loc_active": self.systems.g_loc_active,
            "juice_doses": self.systems.juice_doses,
            "juice_doses_cap": self.systems.juice_doses_cap,
            "juice_active_ticks": self.systems.juice_active_ticks,
            "stim_load": self.systems.stim_load,
            "stim_cooldown_ticks": self.systems.stim_cooldown_ticks,
            "active_patch": dict(self.systems.active_patch) if self.systems.active_patch else None,
            "fleet_order": self.fleet_order,
            "fleet_order_target": self.fleet_order_target,
            "alert_condition": self.alert_condition,
            "dc_priority_deck": self.dc_priority_deck,
            "command_overrides": dict(self.pilot.command_overrides),
            "watch_officers": self.watch_officers.export_state(),
            "completed_contracts": list(self.sector.completed_contracts),
            "active_contract_id": self.sector.active_contract_id,
            "contracts": self.sector.contracts,
            "last_salvage_receipt": dict(self.sector.last_salvage_receipt) if self.sector.last_salvage_receipt else None,
            "last_salvage_rejection": dict(self.sector.last_salvage_rejection) if self.sector.last_salvage_rejection else None,
            "last_rejected_berth": self.sector._last_rejected_berth,
            "cic_pins": [dict(cp) for cp in self.cic_pins],
            "cic_pin_seq": int(self.cic_pin_seq),
        }
        if continuous:
            data.update({
                "assist": {
                    "mode": self.assist.mode, "phase": self.assist.phase,
                    "plan_id": self.assist.plan_id, "target_id": self.assist.target_id,
                    "active_ticks": self.assist.active_ticks, "max_ticks": self.assist.max_ticks,
                    "commanded_heading": dict(self.assist.commanded_heading) if self.assist.commanded_heading else None,
                    "plotted_course": dict(self.assist.plotted_course) if self.assist.plotted_course else None,
                    "course_destination_m": list(self.assist.course_destination_m) if self.assist.course_destination_m else None,
                    "course_max_throttle": self.assist.course_max_throttle,
                    "course_arrival_mode": self.assist.course_arrival_mode,
                    "course_via_waypoints": [list(w) for w in self.assist.course_via_waypoints],
                    "course_leg_index": self.assist.course_leg_index,
                    "transit_stage": self.assist._transit_stage,
                    "thrust_gate_open": self.assist._thrust_gate_open,
                    "countdown_ticks": int(self.assist.countdown_ticks),
                    "hard_flip_fallback_dir": list(self.assist._hard_flip_fallback_dir) if self.assist._hard_flip_fallback_dir else None,
                    "hard_flip_burned": bool(self.assist._hard_flip_burned),
                    "hard_flip_auto_juice": bool(self.assist._hard_flip_auto_juice),
                    "hard_flip_juice_fired": bool(self.assist._hard_flip_juice_fired),
                },
                "policy": {
                    "policy": self.policy.policy, "target_id": self.policy.target_id,
                    "pd_cooldown_ticks": self.policy.pd_cooldown_ticks,
                    "engage_cooldown_ticks": self.policy.engage_cooldown_ticks,
                    "torpedo_cooldown_ticks": self.policy.torpedo_cooldown_ticks,
                    "ordnance_cooldown_ticks": self.policy.ordnance_cooldown_ticks,
                    "shots_fired": self.policy.shots_fired,
                    "intercepts": self.policy.intercepts,
                },
                "eng_standby": self.eng_standby.policy,
                "tether": {
                    "state": self.tether.state,
                    "target_id": self.tether.target_id,
                    "rest_length_m": self.tether.rest_length_m,
                    "spool_mode": self.tether.spool_mode,
                    "last_tension_n": self.tether.last_tension_n,
                    "peak_tension_n": self.tether.peak_tension_n,
                },
                "active_service": dict(self.sector.active_service) if self.sector.active_service else None,
                "salvos": [dict(s) for s in self.salvos],
                "pilot": {
                    "armed": self.pilot.armed,
                    "throttle": self.pilot.throttle,
                    "translation": list(self.pilot.translation),
                    "rate": list(self.pilot.rate),
                },
            })
        return data

    def restore_state(self, data, contacts, *, resume_armed=False):
        if data.get("loadout_id") and str(data["loadout_id"]).lower() != self.systems.loadout_id:
            self.apply_drydock_loadout(str(data["loadout_id"]), require_docked=False)
        if "cargo_kg" in data:
            self.systems.cargo_kg = clamp(float(data["cargo_kg"]), 0.0, self.systems.cargo_cap_kg)
        self.motion.position = tuple(float(x) for x in data["position_m"])
        self.motion.velocity = tuple(float(x) for x in data["velocity_mps"])
        self.motion.q = tuple(float(x) for x in data["q"])
        self.motion.omega_body = tuple(float(x) for x in data.get("omega_body", ZERO))
        self.systems.main_fuel_kg = float(data["main_fuel_kg"])
        self.systems.rcs_fuel_kg = float(data["rcs_fuel_kg"])
        if "unlimited_rcs" in data:
            self.systems.unlimited_rcs = bool(data["unlimited_rcs"])
        self.systems.drive_temp_k = float(data["drive_temp_k"])
        self.systems.heatsink_temp_k = float(data["heatsink_temp_k"])
        self.systems.thermal_trip = bool(data["thermal_trip"])
        self.systems.radiator_deployed = bool(data["radiator_deployed"])
        self.systems.radiator_mode = str(data["radiator_mode"])
        self.systems.reactor_cap = float(data["reactor_cap"])
        self.systems.reactor_health = float(data.get("reactor_health", 1.0))
        self.systems.radiator_health = float(data.get("radiator_health", 1.0))
        self.systems.rcs_health = float(data.get("rcs_health", 1.0))
        self.systems.hud_bus_online = bool(data.get("hud_bus_online", True))
        self.systems.sensors_online = bool(data.get("sensors_online", True))
        self.systems.optics_online = bool(data.get("optics_online", True))
        self.systems.optics_health = clamp(float(data.get("optics_health", 1.0)), 0.0, 1.0)
        self.systems.bridge_shutter_closed = bool(data.get("bridge_shutter_closed", False))
        self.systems.cam_wall_mode = str(data.get("cam_wall_mode", "FWD_OPTICAL")).upper()
        self.systems.jammer_enabled = bool(data.get("jammer_enabled", False))
        self.systems.sas_enabled = bool(data.get("sas_enabled", True))
        self.systems.overdrive = bool(data.get("overdrive", False))
        self.systems.crew_stress = float(data.get("crew_stress", 0.0))
        self.systems.g_loc_active = bool(data.get("g_loc_active", False))
        self.systems.juice_doses = int(data.get("juice_doses", self.systems.juice_doses_cap))
        self.systems.juice_doses_cap = int(data.get("juice_doses_cap", self.systems.juice_doses_cap))
        self.systems.juice_active_ticks = int(data.get("juice_active_ticks", 0))
        self.systems.stim_load = float(data.get("stim_load", 0.0))
        self.systems.stim_cooldown_ticks = int(data.get("stim_cooldown_ticks", 0))
        self.systems.active_patch = dict(data["active_patch"]) if data.get("active_patch") else None
        if isinstance(data.get("compartments"), dict):
            self.compartments.restore_state(data["compartments"])
        self.fleet_order = str(data.get("fleet_order", "MANUAL"))
        self.fleet_order_target = data.get("fleet_order_target")
        if "alert_condition" in data and str(data["alert_condition"]).upper() in ("GREEN", "YELLOW", "RED"):
            self.alert_condition = str(data["alert_condition"]).upper()
        if "dc_priority_deck" in data:
            self.dc_priority_deck = data["dc_priority_deck"]
        if isinstance(data.get("command_overrides"), dict):
            for k in ("engineering", "ops"):
                if k in data["command_overrides"]:
                    self.pilot.command_overrides[k] = bool(data["command_overrides"][k])
        if isinstance(data.get("watch_officers"), dict):
            self.watch_officers.restore_state(data["watch_officers"])
        self.systems.set_bus_split(data["bus_split"])
        self.systems.pd_ammo = int(data["pd_ammo"])
        self.systems.pd_capacitor_mj = float(data.get("pd_capacitor_mj", self.systems.pd_capacitor_mj))
        self.systems.railgun_ammo = int(data["railgun_ammo"])
        if "torpedo_ammo" in data:
            self.systems.torpedo_ammo = int(data["torpedo_ammo"])
        if "ordnance_ammo" in data:
            self.systems.ordnance_ammo = min(self.systems.ordnance_ammo_cap, max(0, int(data["ordnance_ammo"])))
        self.systems.cm_ammo = int(data["cm_ammo"])
        if "probe_ammo" in data:
            self.systems.probe_ammo = min(self.systems.probe_ammo_cap, max(0, int(data["probe_ammo"])))
        if "spare_parts" in data:
            self.systems.spare_parts = min(self.systems.spare_parts_cap, max(0, int(data["spare_parts"])))
        for k, st in data.get("banks", {}).items():
            if k in self.systems.banks:
                self.systems.banks[k].status = st
        if "sensors_health" in data:
            self.sensors.health = float(data["sensors_health"])
        if "sensor_mode" in data:
            self.sensors.set_mode(data["sensor_mode"])
        if "sensor_ping_ticks" in data:
            self.sensors.ping_active_ticks = int(data["sensor_ping_ticks"])
        if "sensor_ping_cooldown_ticks" in data:
            self.sensors.ping_cooldown_ticks = int(data["sensor_ping_cooldown_ticks"])
        if "unmasked_ids" in data:
            self.sensors.unmasked_ids = {str(x) for x in data["unmasked_ids"]}
        if isinstance(data.get("sensors_state"), dict):
            self.sensors.restore_state(data["sensors_state"])
        if "iff_mode" in data:
            m = str(data["iff_mode"]).upper()
            if m in VALID_IFF_MODES:
                self.iff_mode = m
        if "iff_code" in data:
            self.iff_code = str(data["iff_code"])
        if "iff_compromised" in data:
            self.iff_compromised = bool(data["iff_compromised"])
        if isinstance(data.get("pdc"), dict):
            self.pdc.restore_state(data["pdc"])
        if "target_subsystem" in data:
            self.target_subsystem = data["target_subsystem"]
        if isinstance(data.get("rail_align_request"), dict):
            self.rail_align_request = dict(data["rail_align_request"])
        else:
            self.rail_align_request = None
        if "fc_target_id" in data:
            self.fc_target_id = data["fc_target_id"]
        if "fc_state" in data:
            self.fc_state = str(data.get("fc_state", "IDLE")).upper()
        if "fc_progress" in data:
            self.fc_progress = clamp(float(data.get("fc_progress", 0.0)), 0.0, 1.0)
        if "fc_break_reason" in data:
            self.fc_break_reason = str(data.get("fc_break_reason", ""))
        if "fc_broken_ticks" in data:
            self.fc_broken_ticks = max(0, int(data.get("fc_broken_ticks", 0)))
        if "fc_salvo_size" in data:
            self.fc_salvo_size = max(1, min(4, int(data.get("fc_salvo_size", 2))))
        if isinstance(data.get("salvo_queue"), list):
            self.salvo_queue = [dict(item) for item in data["salvo_queue"] if isinstance(item, dict)]
        self.subsystems = SubsystemSet(seed=self.seed, initial=data.get("subsystems"))
        if data.get("active_berth_id") and data["active_berth_id"] in self.sector.berth_ids:
            self.sector.select_berth(data["active_berth_id"], contacts, self.docking)
        if data.get("dock_latched") and self.docking.berth is not None:
            self.docking.state = "HARD_LATCH"
            off = data.get("dock_latched_offset_m")
            if isinstance(off, list) and len(off) == 3:
                self.docking.latched_offset_m = tuple(float(x) for x in off)
            else:
                self.docking.latched_offset_m = sub(self.motion.position, self.docking.berth.position_m)
            self.docking.evaluate(self.motion)
        if "credits" in data:
            self.sector.credits = int(data["credits"])
        self.sector.completed_contracts = list(data.get("completed_contracts", []))
        self.sector.active_contract_id = data.get("active_contract_id")
        if data.get("contracts"):
            self.sector.contracts = {k: dict(v) for k, v in data["contracts"].items()}
        for cid in self.sector.completed_contracts:
            if cid in self.sector.contracts:
                self.sector.contracts[cid]["status"] = "COMPLETED"
        if "last_salvage_receipt" in data:
            self.sector.last_salvage_receipt = dict(data["last_salvage_receipt"]) if data["last_salvage_receipt"] else None
        if "last_salvage_rejection" in data:
            self.sector.last_salvage_rejection = dict(data["last_salvage_rejection"]) if data["last_salvage_rejection"] else None
        if "last_rejected_berth" in data:
            self.sector._last_rejected_berth = data["last_rejected_berth"]
        if isinstance(data.get("cic_pins"), list):
            self.cic_pins = [dict(cp) for cp in data["cic_pins"][-6:] if isinstance(cp, dict)]
        self.cic_pin_seq = int(data.get("cic_pin_seq", len(self.cic_pins)))
        if "assist" in data:
            a = data["assist"]
            self.assist.mode = a["mode"]
            self.assist.phase = a["phase"]
            self.assist.plan_id = int(a["plan_id"])
            self.assist.target_id = a["target_id"]
            self.assist.active_ticks = int(a["active_ticks"])
            self.assist.max_ticks = int(a["max_ticks"])
            self.assist.commanded_heading = dict(a["commanded_heading"]) if a.get("commanded_heading") else None
            self.assist.plotted_course = dict(a["plotted_course"]) if a.get("plotted_course") else None
            self.assist.course_destination_m = tuple(float(x) for x in a["course_destination_m"]) if a.get("course_destination_m") else None
            self.assist.course_max_throttle = float(a.get("course_max_throttle", 1.0))
            self.assist.course_arrival_mode = str(a.get("course_arrival_mode", "RENDEZVOUS"))
            self.assist.course_via_waypoints = [tuple(float(x) for x in w) for w in a.get("course_via_waypoints", ())]
            self.assist.course_leg_index = int(a.get("course_leg_index", 0))
            self.assist._transit_stage = str(a.get("transit_stage", ""))
            self.assist._thrust_gate_open = bool(a.get("thrust_gate_open", False))
            self.assist.countdown_ticks = max(0, int(a.get("countdown_ticks", 0)))
            fb_dir = a.get("hard_flip_fallback_dir")
            self.assist._hard_flip_fallback_dir = tuple(float(x) for x in fb_dir) if isinstance(fb_dir, list) and len(fb_dir) == 3 else None
            self.assist._hard_flip_burned = bool(a.get("hard_flip_burned", False))
            self.assist._hard_flip_auto_juice = bool(a.get("hard_flip_auto_juice", True))
            self.assist._hard_flip_juice_fired = bool(a.get("hard_flip_juice_fired", False))
        if "policy" in data:
            p = data["policy"]
            self.policy.policy = p["policy"]
            self.policy.target_id = p["target_id"]
            self.policy.pd_cooldown_ticks = int(p["pd_cooldown_ticks"])
            self.policy.engage_cooldown_ticks = int(p["engage_cooldown_ticks"])
            self.policy.torpedo_cooldown_ticks = int(p.get("torpedo_cooldown_ticks", 0))
            self.policy.ordnance_cooldown_ticks = int(p.get("ordnance_cooldown_ticks", 0))
            self.policy.shots_fired = int(p["shots_fired"])
            self.policy.intercepts = int(p["intercepts"])
        if "eng_standby" in data:
            self.eng_standby.policy = str(data["eng_standby"])
        if "tether" in data:
            self.tether.state = data["tether"]["state"]
            self.tether.target_id = data["tether"]["target_id"]
            self.tether.last_tension_n = float(data["tether"].get("last_tension_n", 0.0))
            self.tether.peak_tension_n = float(data["tether"].get("peak_tension_n", 0.0))
            self.tether.spool_mode = str(data["tether"].get("spool_mode", "HOLD")).upper()
            if "rest_length_m" in data["tether"]:
                self.tether.rest_length_m = float(data["tether"]["rest_length_m"])
        if "active_service" in data:
            self.sector.active_service = dict(data["active_service"]) if data["active_service"] else None
        if "salvos" in data:
            self.salvos = [dict(s) for s in data["salvos"]]
        if resume_armed and "pilot" in data:
            pl = data["pilot"]
            self.pilot.armed = bool(pl["armed"])
            self.pilot.throttle = float(pl["throttle"])
            self.pilot.translation = tuple(float(x) for x in pl["translation"])
            self.pilot.rate = tuple(float(x) for x in pl["rate"])
