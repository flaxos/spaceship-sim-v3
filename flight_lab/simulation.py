"""Authoritative fixed-step simulation for Sprints 2-9 (single-ship and Horizon fleet Fog-of-War)."""
from copy import deepcopy
import json
from pathlib import Path
import shlex
import uuid

from .ai import step_npc_contact
from .balance import get_difficulty
from .fleet import DT, HZ, ShipActor
from .fleet_c2 import FleetC2Manager
from .gravity import GravitySource, dominant_source, segment_occluded_by_gravity, step_ephemeris, step_orbiting_contact, verlet_step
from .mission_brief import build_mission_brief
from .motion import IDENTITY, ZERO, add, clamp, dot, norm, normalize, rotate, scale, sub
from .narrative import NarrativeDirector
from .nav_guidance import compute_nav_guidance
from .nl_bridge import summarize_bridge_context, translate_intent, validate_translator_actions
from .operations import make_operation
from .probes import export_probes, restore_probes, step_probes
from .sandbox import LivingBeltSandbox
from .scenarios import load_scenario, validate_manifest
from .sensors import ship_emission
from .shakedown import ShakedownDirector
from .shipos import HELP_TEXT, build_plan_from_actions, format_status
from .subsystems import SubsystemSet
from .tether import VALID_TRANSFER_RESOURCES, step_umbilical_transfer
from .theater import THEATER_SECTORS, get_theater_sector
from .wire import VERSION_V2


def _make_ship_actor(ship_cfg, manifest, *, epoch, seed, ceiling, solo_mode, join_token,
                     hull_id_override, loadout_id_override, sector_save_path, shared_sequences, shared_authenticated, index):
    return ShipActor(
        ship_cfg, manifest,
        epoch=epoch, seed=seed, ceiling=ceiling, solo_mode=solo_mode,
        join_token=join_token, hull_id_override=hull_id_override,
        loadout_id_override=loadout_id_override,
        sector_save_path=sector_save_path, shared_sequences=shared_sequences,
        shared_authenticated=shared_authenticated, index=index,
    )


class Simulation:
    protocol_version = VERSION_V2

    def __init__(self, scenario_id="flight_lab_02", *, ceiling=1.0, seed=None,
                 epoch=None, solo_mode=True, join_token=None, hull_id=None, loadout_id=None,
                 sector_save_path=None, translator=None, comms_delay=False, comms_scale_mps=15000.0,
                 difficulty=None, manifest_data=None, attribute_pack=None):
        self.manifest = validate_manifest(deepcopy(manifest_data)) if manifest_data is not None else load_scenario(scenario_id)
        self.fixture = self.manifest["scenario_id"]
        raw_pack = attribute_pack if attribute_pack is not None else self.manifest.get("attribute_pack")
        if raw_pack:
            from .creation.attributes_schema import resolve_attribute_pack

            self.attribute_pack = resolve_attribute_pack(raw_pack)
        else:
            self.attribute_pack = None
        self.attribute_pack_id = (
            str(self.attribute_pack.get("pack_id"))
            if isinstance(self.attribute_pack, dict)
            else "stock_canonical"
        )
        self.ai_tuning = (
            dict(self.attribute_pack.get("npc_profiles") or {})
            if isinstance(self.attribute_pack, dict)
            else None
        )
        self.difficulty, self.balance = get_difficulty(
            difficulty if difficulty is not None else self.manifest.get("difficulty", "spacer"),
            attribute_pack=self.attribute_pack,
        )
        self.seed = int(self.manifest["seed"] if seed is None else seed)
        self.epoch = uuid.uuid4().hex if epoch is None else epoch
        self.ceiling = ceiling
        self.solo_mode = solo_mode
        self.sector_save_path = sector_save_path
        self.translator = translator
        self.defer_async_nl = False
        self.pending_nl_jobs = []
        self.comms_delay = bool(comms_delay or self.manifest.get("comms_delay", False))
        scale_val = comms_scale_mps if comms_scale_mps != 15000.0 else self.manifest.get("comms_scale_mps", comms_scale_mps)
        self.comms_scale_mps = max(100.0, float(scale_val))
        self.comms_seq = 0
        self.pending_comms = []
        self.tick = 0
        self.theater_enabled = bool(self.manifest.get("theater_sector"))
        self.sector_id = str(self.manifest.get("theater_sector") or self.fixture)
        self.sector_title = str(
            THEATER_SECTORS[self.sector_id]["title"]
            if self.sector_id in THEATER_SECTORS
            else self.manifest.get("title", self.fixture)
        )
        self.sector_jumps = 0
        self.theater_cache = {}

        self.gravity_sources = [GravitySource.from_dict(g) for g in self.manifest.get("gravity_sources", ())]
        self._shared_sequences = {}
        self._shared_authenticated = set()
        self.session_ships = {}
        self.session_ready = {}
        self.active_transfers = []
        self.transfer_seq = 0
        self.transfer_completed_count = 0
        self.fleet_c2 = FleetC2Manager()
        self.narrative = NarrativeDirector(self.manifest)
        if isinstance(self.attribute_pack, dict):
            manifest_narr = self.manifest.get("narrative") or {}
            if not manifest_narr.get("initial_reputation"):
                for fid, fdoc in (self.attribute_pack.get("factions") or {}).items():
                    if fid in self.narrative.reputation and isinstance(fdoc, dict):
                        self.narrative.reputation[fid] = int(fdoc.get("initial_reputation", 0))
        self.shakedown = ShakedownDirector() if self.manifest["objective"]["type"] == "ship_shakedown" else None

        ship_cfgs = self.manifest.get("ships") or [dict(self.manifest["ship"], id=self.manifest["ship"].get("id", "lab_ship"), faction="alpha")]
        self.ships = {}
        for idx, scfg in enumerate(ship_cfgs):
            actor = _make_ship_actor(
                scfg, self.manifest,
                epoch=self.epoch, seed=self.seed, ceiling=ceiling, solo_mode=solo_mode,
                join_token=join_token, hull_id_override=(hull_id if idx == 0 else None),
                loadout_id_override=(loadout_id if idx == 0 else None),
                sector_save_path=sector_save_path,
                shared_sequences=self._shared_sequences,
                shared_authenticated=self._shared_authenticated,
                index=idx,
            )
            if scfg.get("initial_hud_blackout"):
                actor.systems.hud_bus_online = False
            if scfg.get("initial_bank_b_status"):
                actor.systems.banks["b"].status = str(scfg["initial_bank_b_status"]).upper()
            if "initial_main_fuel_kg" in scfg:
                actor.systems.main_fuel_kg = float(scfg["initial_main_fuel_kg"])
            if isinstance(self.attribute_pack, dict) and isinstance(self.attribute_pack.get("watch_officer"), dict):
                actor.watch_officers.tuning = dict(self.attribute_pack["watch_officer"])
            self.ships[actor.ship_id] = actor
        self.primary_ship_id = next(iter(self.ships))

        self.contacts = [self._build_contact(c, idx) for idx, c in enumerate(self.manifest["contacts"])]
        self.sandbox = LivingBeltSandbox(seed=self.seed) if self.manifest.get("living_sandbox") else None
        if self.sandbox is not None:
            self.sandbox.populate_initial(self)

        self.faults = [dict(f, triggered=False) for f in self.manifest.get("faults", ())]
        self.salvo_seq = 0
        self.outbound_salvos = []
        self.projectiles = []
        self.proj_seq = 0
        self.countermeasures = []
        self.cm_seq = 0
        self.probes = []
        self.probe_seq = 0
        self.npc_hit_seq = 0
        self.hostile_cooldown = 90
        self.finished = False
        self.outcome = "IN_PROGRESS"
        self.debrief = None
        self._stranded_ticks = 0
        self._mission_brief = build_mission_brief(self.manifest)

        self._sync_ephemeris(0.0)
        self._refresh_all_tracks()
        self.operation = make_operation(self)

    def _build_contact(self, c, idx):
        item = {
            "id": c["id"],
            "kind": c.get("kind", "beacon"),
            "position_m": [float(x) for x in c["position_m"]],
            "velocity_mps": [float(x) for x in c.get("velocity_mps", ZERO)],
            "mass_kg": float(c.get("mass_kg", 900.0)),
            "emission": float(c.get("emission", 1.0)),
            "base_emission": float(c.get("base_emission", c.get("emission", 1.0))),
            "hostile": bool(c.get("hostile", False)),
            "forward_world": c.get("forward_world"),
            "up_world": c.get("up_world"),
            "gravity_bound": bool(c.get("gravity_bound", False)),
            "ai_profile": c.get("ai_profile"),
            "ai_max_accel": float(c.get("ai_max_accel", 6.0)),
            "standoff_m": float(c.get("standoff_m", 1800.0)),
            "escort_target_id": c.get("escort_target_id"),
            "cm_ammo": int(c.get("cm_ammo", 0)),
            "pd_ammo": int(c.get("pd_ammo", 0)),
            "ai_cm_cooldown": 0,
            "ai_pd_cooldown": 0,
        }
        for ek in (
            "dest_sector", "jump_radius_m", "orbit_parent", "orbit_radius_m",
            "orbit_phase_rad", "orbit_omega_rad_s", "orbit_inclination_rad",
            "iff_mode", "iff_code", "hull_id", "anonymous_until_tracked", "thermal_burst",
        ):
            if ek in c:
                item[ek] = dict(c[ek]) if isinstance(c[ek], dict) else c[ek]
        if c.get("hostile") or "subsystems" in c:
            item["subsystems"] = SubsystemSet(seed=self.seed + idx, initial=c.get("subsystems"))
        return item

    def _sync_ephemeris(self, sim_time_s):
        if self.gravity_sources:
            self.gravity_sources = step_ephemeris(self.gravity_sources, sim_time_s)
        by_id = {g.id: g for g in self.gravity_sources}
        for c in self.contacts:
            if c.get("orbit_parent"):
                step_orbiting_contact(c, by_id, sim_time_s)
        for ship in self.ships.values():
            if ship.docking.berth is not None:
                bc = self._find_contact(ship.docking.berth.id)
                if bc:
                    ship.docking.berth.position_m = tuple(bc["position_m"])
                    ship.docking.berth.velocity_mps = tuple(bc["velocity_mps"])

    def transit_gates_for(self, ship):
        gates = []
        for c in self.contacts:
            if c.get("kind") != "gate" or not c.get("dest_sector"):
                continue
            gpos = tuple(c["position_m"])
            rng = norm(sub(gpos, ship.motion.position))
            rad = float(c.get("jump_radius_m", 600.0))
            gates.append({
                "id": str(c["id"]),
                "dest_sector": str(c["dest_sector"]),
                "position_m": list(gpos),
                "jump_radius_m": rad,
                "range_m": round(rng, 1),
                "in_corridor": rng <= rad,
            })
        return gates

    def _snapshot_sector_cache(self):
        saved = {}
        for c in self.contacts:
            if "subsystems" in c or c.get("hostile") or c.get("kind") == "salvage":
                saved[c["id"]] = {
                    "hostile": bool(c.get("hostile", False)),
                    "position_m": list(c["position_m"]),
                    "velocity_mps": list(c["velocity_mps"]),
                    **({"subsystems": {k: {"health": n.health, "status": n.status} for k, n in c["subsystems"].nodes.items()}} if "subsystems" in c else {}),
                }
        self.theater_cache[self.sector_id] = saved

    def _apply_sector_cache(self, sector_id):
        cached = self.theater_cache.get(sector_id)
        if not isinstance(cached, dict):
            return
        for c in self.contacts:
            st = cached.get(c["id"])
            if not isinstance(st, dict):
                continue
            if "hostile" in st:
                c["hostile"] = bool(st["hostile"])
            if "position_m" in st:
                c["position_m"] = list(st["position_m"])
            if "velocity_mps" in st:
                c["velocity_mps"] = list(st["velocity_mps"])
            if "subsystems" in st:
                c["subsystems"] = SubsystemSet(seed=self.seed, initial=st["subsystems"])

    def jump_sector(self, ship, dest_sector, session, events):
        if not self.theater_enabled:
            return "theater_unavailable"
        dest_key = str(dest_sector or "").lower()
        if dest_key not in THEATER_SECTORS:
            return f"unknown_sector:{dest_sector}"
        if dest_key == self.sector_id:
            return "already_in_sector"
        if ship.docking.latched:
            return "docked_latched"
        gate = next((c for c in self.contacts if c.get("kind") == "gate" and c.get("dest_sector") == dest_key), None)
        if gate is None:
            return f"no_transit_gate:{dest_key}"
        rng = norm(sub(ship.motion.position, tuple(gate["position_m"])))
        if rng > float(gate.get("jump_radius_m", 600.0)):
            return "outside_gate_corridor"
        if norm(ship.motion.velocity) > 45.0:
            return "gate_speed_too_high"

        from_sector = self.sector_id
        self._snapshot_sector_cache()
        sec_data = get_theater_sector(dest_key)
        self.sector_id = sec_data["sector_id"]
        self.sector_title = sec_data["title"]
        self.gravity_sources = [GravitySource.from_dict(g) for g in sec_data.get("gravity_sources", ())]
        self.contacts = [self._build_contact(c, idx) for idx, c in enumerate(sec_data["contacts"])]
        self._apply_sector_cache(self.sector_id)
        self._sync_ephemeris(self.tick * DT)

        self.projectiles.clear()
        self.outbound_salvos.clear()
        self.countermeasures.clear()
        self.probes.clear()
        self.pending_comms.clear()
        self.sector_jumps += 1

        ret_gate = next((c for c in self.contacts if c.get("kind") == "gate" and c.get("dest_sector") == from_sector), None)
        if ret_gate is not None:
            gp = tuple(float(x) for x in ret_gate["position_m"])
            inward = normalize(scale(gp, -1.0), fallback=(1.0, 0.0, 0.0))
            spawn_pos = add(gp, scale(inward, 220.0))
        else:
            spawn_pos = tuple(float(x) for x in sec_data.get("spawn_position_m", ZERO))

        for s in self.ships.values():
            s.salvos.clear()
            s.assist.abort("sector_transit")
            s.tether.detach()
            s.sector.reset_for_sector(self.contacts, s.docking)
            s.motion.position = spawn_pos
            s.motion.velocity = ZERO
            s.motion.omega_body = ZERO
            s.motion.q = IDENTITY
            s.pilot.latch(self.tick, "cut")
        self._refresh_all_tracks()
        ship.add_alert(self.tick, "INFO", "sector_jumped", f"Gate transit complete: {from_sector.upper()} -> {self.sector_id.upper()}")
        events.append(ship.event(
            self.tick,
            "sector_jumped",
            session=session,
            seat="helm",
            extra={"from_sector": from_sector, "to_sector": self.sector_id, "sector_jumps": self.sector_jumps},
        ))
        return None

    @property
    def primary_ship(self):
        return self.ships[self.primary_ship_id]

    @property
    def ship_ids(self):
        return tuple(self.ships.keys())

    # Compatibility delegates to primary ship for single-ship S2-S8 callers & unit tests
    @property
    def motion(self): return self.primary_ship.motion
    @property
    def systems(self): return self.primary_ship.systems
    @property
    def subsystems(self): return self.primary_ship.subsystems
    @subsystems.setter
    def subsystems(self, val): self.primary_ship.subsystems = val
    @property
    def pilot(self): return self.primary_ship.pilot
    @property
    def assist(self): return self.primary_ship.assist
    @property
    def docking(self): return self.primary_ship.docking
    @property
    def tether(self): return self.primary_ship.tether
    @property
    def sensors(self): return self.primary_ship.sensors
    @property
    def policy(self): return self.primary_ship.policy
    @property
    def eng_standby(self): return self.primary_ship.eng_standby
    @property
    def sector(self): return self.primary_ship.sector
    @property
    def tracks(self): return self.primary_ship.tracks
    @tracks.setter
    def tracks(self, val): self.primary_ship.tracks = val
    @property
    def salvos(self): return self.primary_ship.salvos
    @property
    def chat_log(self): return self.primary_ship.chat_log
    @property
    def draft_plans(self): return self.primary_ship.draft_plans
    @property
    def last_draft(self): return self.primary_ship.last_draft
    @property
    def alerts(self): return self.primary_ship.alerts
    @property
    def requested(self): return self.primary_ship.requested
    @property
    def available(self): return self.primary_ship.available
    @property
    def delivered(self): return self.primary_ship.delivered
    @property
    def compartments(self): return self.primary_ship.compartments
    @property
    def rcs_requested(self): return self.primary_ship.rcs_requested
    @property
    def rcs_force(self): return self.primary_ship.rcs_force
    @property
    def angular_rate(self): return self.primary_ship.angular_rate
    @property
    def reasons(self): return self.primary_ship.reasons
    @property
    def dwell_ticks(self): return self.primary_ship.dwell_ticks
    @property
    def player_hit_seq(self): return self.primary_ship.player_hit_seq
    @property
    def crew_changes(self): return self.primary_ship.crew_changes
    @property
    def owner(self): return self.primary_ship.pilot.owner
    @property
    def last_refresh_tick(self): return self.primary_ship.pilot.last_refresh_tick

    def last_refresh_ticks(self):
        return {sid: s.pilot.last_refresh_tick for sid, s in self.ships.items()}

    def peer_ship(self, session):
        sid = self.session_ships.get(session, self.primary_ship_id)
        return sid if sid in self.ships else self.primary_ship_id

    def held_seats_for(self, session):
        sid = self.peer_ship(session)
        return self.ships[sid].pilot.held_seats(session)

    def draft_for(self, session, current):
        sid = self.peer_ship(session)
        return self.ships[sid].draft_plans.get(session, current.get("draft_plan"))

    def find_entity(self, eid, *, exclude_ship=None):
        if eid is None:
            return None
        for c in self.contacts:
            if c["id"] == eid:
                return c
        other = self.ships.get(eid)
        if other is not None and other.ship_id != exclude_ship:
            return other.as_contact()
        return None

    def _find_contact(self, cid):
        for c in self.contacts:
            if c["id"] == cid:
                return c
        return None

    def primary_target_id(self, ship):
        if self.shakedown is not None:
            return self.shakedown.active_target_id
        if getattr(self, "operation", None) and getattr(self.operation, "captured", False):
            return "south_berth"
        obj = self.manifest["objective"]
        otype = obj["type"]
        if otype == "dock_or_abort":
            return obj["berth_id"]
        if otype == "encounter_survive_or_neutralize":
            return obj["safe_id"]
        if otype == "sector_sandbox":
            return ship.docking.berth.id if ship.docking.berth else obj["berth_id"]
        if otype in ("fleet_skirmish", "fleet_coop"):
            for other in self.ships.values():
                if other.ship_id != ship.ship_id and other.faction != ship.faction:
                    return other.ship_id
            if obj.get("hostile_id"):
                return obj["hostile_id"]
            for c in self.contacts:
                if c.get("kind") in ("beacon", "berth", "hostile"):
                    return c["id"]
            for other in self.ships.values():
                if other.ship_id != ship.ship_id:
                    return other.ship_id
        return obj.get("target_id", self.contacts[0]["id"])

    def _refresh_tracks(self):
        self._refresh_all_tracks()

    def _refresh_all_tracks(self, events=None):
        all_ships = tuple(self.ships.values())
        s_scale = float(self.balance.get("sensor_range_scale", 1.0))
        for ship in all_ships:
            ship.refresh_tracks(
                self.tick, self.contacts, all_ships, self.countermeasures, self.gravity_sources,
                sensor_scale=s_scale, events=events, probes=self.probes,
            )

    @staticmethod
    def _kill_kind_for(hit_key):
        if hit_key == "reactor":
            return "reactor_breach"
        if hit_key in ("drive_a", "drive_b"):
            return "mobility_kill"
        return "hull_shatter"

    def _apply_contact_hit(self, c, owner_ship, damage, *, targeted, preferred_subsystem=None, precision=False, events):
        subs = c.get("subsystems")
        scaled_dmg = float(damage) * float(self.balance.get("outgoing_damage_scale", 1.0))
        hit_key, hit_node = subs.apply_hit(
            self.npc_hit_seq + 1, damage=scaled_dmg, targeted=targeted, preferred_subsystem=preferred_subsystem,
        )
        self.npc_hit_seq += 1
        events.append(owner_ship.event(self.tick, "target_subsystem_hit", extra={
            "target_id": c["id"],
            "subsystem": hit_key,
            "status": hit_node["status"],
            "precision": bool(precision),
            "health_after": round(float(hit_node["health"]), 3),
            "damage": round(scaled_dmg, 3),
        }))
        pre_kill_vel = [round(float(v), 2) for v in c.get("velocity_mps", ZERO)]
        if subs.node("drive_a").status in ("OFFLINE", "DESTROYED") or subs.node("drive_b").status in ("OFFLINE", "DESTROYED"):
            c["velocity_mps"] = [v * 0.5 for v in c["velocity_mps"]]
        if subs.mission_kill():
            c["hostile"] = False
            c["velocity_mps"] = [0.0, 0.0, 0.0]
            kkind = self._kill_kind_for(hit_key)
            owner_ship.add_alert(self.tick, "INFO", "target_neutralized", f"Contact {c['id']} mission-killed ({hit_key} {hit_node['status']})")
            events.append(owner_ship.event(self.tick, "target_neutralized", extra={
                "target_id": c["id"],
                "subsystem": hit_key,
                "kill_kind": kkind,
                "position_m": [round(float(x), 2) for x in c["position_m"]],
                "velocity_mps": pre_kill_vel,
            }))

    def _retarget_smart_salvo(self, salvo, old_target_id, owner_ship, events):
        """Find nearest unoccluded hostile contact or ship within 3,500 m when a smart seeker's target dies."""
        s_pos = tuple(salvo["position_m"])
        s_faction = salvo.get("faction", owner_ship.faction)
        best = None
        for c in self.contacts:
            if c.get("id") == old_target_id:
                continue
            subs = c.get("subsystems")
            if not (c.get("hostile") and subs and not subs.mission_kill()):
                continue
            if s_faction != "alpha":
                continue
            c_pos = tuple(c["position_m"])
            d_m = norm(sub(c_pos, s_pos))
            if d_m > 3500.0:
                continue
            if self.gravity_sources and segment_occluded_by_gravity(s_pos, c_pos, self.gravity_sources) is not None:
                continue
            if best is None or d_m < best[0]:
                best = (d_m, "contact", c, c["id"])
        for sh in self.ships.values():
            if sh.ship_id in (old_target_id, owner_ship.ship_id) or sh.faction == s_faction or sh.subsystems.mission_kill():
                continue
            d_m = norm(sub(sh.motion.position, s_pos))
            if d_m > 3500.0:
                continue
            if self.gravity_sources and segment_occluded_by_gravity(s_pos, sh.motion.position, self.gravity_sources) is not None:
                continue
            if best is None or d_m < best[0]:
                best = (d_m, "ship", sh, sh.ship_id)
        if best is None:
            return None, None
        _, r_kind, r_obj, new_id = best
        salvo["target_id"] = new_id
        owner_ship.add_alert(self.tick, "INFO", "smart_ordnance_retargeted", f"{salvo['id']} retargeted -> {new_id}")
        events.append(owner_ship.event(self.tick, "smart_ordnance_retargeted", extra={
            "salvo_id": salvo["id"],
            "from_target_id": old_target_id,
            "target_id": new_id,
        }))
        return r_kind, r_obj

    def _step_salvo(self, salvo, target_pos, target_vel, target_id, owner_ship, events):
        if "ttl" in salvo:
            salvo["ttl"] -= 1
            if salvo["ttl"] <= 0:
                salvo["active"] = False
                return False
        prev_pos = tuple(salvo["position_m"])
        prev_vel = tuple(salvo["velocity_mps"])
        acc = ZERO
        if salvo.get("guided", False):
            arm_left = int(salvo.get("arm_ticks", 0))
            if arm_left > 0:
                salvo["arm_ticks"] = arm_left - 1
            elif target_pos is not None:
                spoof_r = float(salvo.get("cm_spoof_radius_m", 420.0))
                if target_id not in self.ships:
                    for cm in self.countermeasures:
                        if not cm.get("active", True):
                            continue
                        if cm.get("owner_ship") == target_id and norm(sub(prev_pos, tuple(cm["position_m"]))) <= spoof_r:
                            salvo["active"] = False
                            events.append(owner_ship.event(self.tick, "cm_spoof", extra={"salvo_id": salvo["id"], "target_id": target_id}))
                            return False
                if not self.gravity_sources or segment_occluded_by_gravity(prev_pos, target_pos, self.gravity_sources) is None:
                    r_to = sub(target_pos, prev_pos)
                    d_to = norm(r_to)
                    if d_to > 1.0:
                        max_closing = float(salvo.get("max_closing", 650.0))
                        max_acc = float(salvo.get("max_accel", 65.0))
                        closing_spd = clamp(d_to * 0.70, 160.0, max_closing)
                        des_vel = add(target_vel, scale(r_to, closing_spd / d_to))
                        dv = sub(des_vel, prev_vel)
                        dv_m = norm(dv)
                        if dv_m > 1e-6:
                            acc = scale(dv, min(max_acc, dv_m * 4.0) / dv_m)
        if salvo.get("gravity_bound", False) and self.gravity_sources:
            new_pos, new_vel = verlet_step(prev_pos, prev_vel, acc, self.gravity_sources, DT)
        else:
            new_vel = tuple(prev_vel[i] + acc[i] * DT for i in range(3))
            new_pos = tuple(prev_pos[i] + new_vel[i] * DT for i in range(3))
        if self.gravity_sources and segment_occluded_by_gravity(prev_pos, new_pos, self.gravity_sources) is not None:
            salvo["active"] = False
            return False
        salvo["position_m"] = list(new_pos)
        salvo["velocity_mps"] = list(new_vel)
        return True

    def _resolve_comms_pos(self, endpoint_id):
        if endpoint_id in self.ships:
            return self.ships[endpoint_id].motion.position
        ent = self.find_entity(endpoint_id)
        if ent is not None and ent.get("position_m") is not None:
            return tuple(float(x) for x in ent["position_m"])
        return None

    def enqueue_comms(self, kind, from_ship_id, to_ship_id, payload, *, summary, events=None):
        self.comms_seq += 1
        src_pos = self._resolve_comms_pos(from_ship_id)
        dst_pos = self._resolve_comms_pos(to_ship_id)
        dist_m = norm(sub(dst_pos, src_pos)) if (src_pos is not None and dst_pos is not None) else 0.0
        delay_ticks = max(12, int(round((dist_m / self.comms_scale_mps) * HZ)))
        occ = bool(
            self.gravity_sources and src_pos is not None and dst_pos is not None
            and segment_occluded_by_gravity(src_pos, dst_pos, self.gravity_sources) is not None
        )
        pkt = {
            "id": f"tx_{self.comms_seq}",
            "kind": kind,
            "from_ship": from_ship_id,
            "to_ship": to_ship_id,
            "payload": dict(payload),
            "summary": str(summary)[:80],
            "sent_tick": int(self.tick),
            "deliver_tick": int(self.tick + delay_ticks),
            "eta_ticks": int(delay_ticks),
            "occluded": occ,
        }
        self.pending_comms.append(pkt)
        src_ship = self.ships.get(from_ship_id)
        if src_ship is not None:
            src_ship.add_alert(
                self.tick,
                "INFO",
                "comms_queued",
                f"TX {pkt['id']} queued -> {to_ship_id.upper()} ({delay_ticks / float(HZ):.1f}s{' OCC' if occ else ''})",
            )
            if isinstance(events, list):
                events.append(src_ship.event(self.tick, "comms_queued", extra={
                    "comms_id": pkt["id"], "kind": kind, "to_ship": to_ship_id, "delay_ticks": delay_ticks, "occluded": occ,
                }))
        return pkt

    def visible_comms_for(self, ship_id):
        out = []
        for pkt in self.pending_comms:
            if pkt["from_ship"] == ship_id or pkt["to_ship"] == ship_id:
                out.append({
                    "id": pkt["id"],
                    "kind": pkt["kind"],
                    "from_ship": pkt["from_ship"],
                    "to_ship": pkt["to_ship"],
                    "summary": pkt["summary"],
                    "eta_ticks": int(pkt["eta_ticks"]),
                    "eta_s": round(float(pkt["eta_ticks"]) / float(HZ), 1),
                    "occluded": bool(pkt["occluded"]),
                })
        return out

    def _step_comms(self, events):
        if not self.pending_comms:
            return
        remaining = []
        for pkt in self.pending_comms:
            src_pos = self._resolve_comms_pos(pkt["from_ship"])
            dst_pos = self._resolve_comms_pos(pkt["to_ship"])
            occ = bool(
                self.gravity_sources and src_pos is not None and dst_pos is not None
                and segment_occluded_by_gravity(src_pos, dst_pos, self.gravity_sources) is not None
            )
            pkt["occluded"] = occ
            pkt["eta_ticks"] = max(0, int(pkt["deliver_tick"]) - int(self.tick))
            if self.tick >= int(pkt["deliver_tick"]) and not occ:
                kind = pkt["kind"]
                payload = pkt["payload"]
                src_ship = self.ships.get(pkt["from_ship"])
                dst_ship = self.ships.get(pkt["to_ship"])
                if kind in ("chat", "relay_chat"):
                    if dst_ship is not None and dst_ship.ship_id != pkt["from_ship"]:
                        dst_ship.chat_seq += 1
                        dst_ship.chat_log.append({
                            "id": dst_ship.chat_seq,
                            "tick": self.tick,
                            "session": payload.get("session"),
                            "seat": payload.get("seat", "comms"),
                            "text": f"[{pkt['from_ship'].upper()}] {payload.get('text', '')}",
                        })
                        if len(dst_ship.chat_log) > 24:
                            dst_ship.chat_log.pop(0)
                        events.append(dst_ship.event(self.tick, "comms_delivered", extra={
                            "comms_id": pkt["id"], "kind": kind, "from_ship": pkt["from_ship"], "text": payload.get("text", ""),
                        }))
                    if src_ship is not None:
                        events.append(src_ship.event(self.tick, "comms_delivered", extra={
                            "comms_id": pkt["id"], "kind": kind, "to_ship": pkt["to_ship"],
                        }))
                elif kind == "fleet_order" and dst_ship is not None:
                    order = str(payload.get("order", "MANUAL")).upper()
                    target_id = payload.get("target_id")
                    if dst_ship.pilot.owner is None or order == "MANUAL":
                        if order == "MANUAL":
                            dst_ship.fleet_order = "MANUAL"
                            dst_ship.fleet_order_target = None
                            dst_ship.assist.abort("fleet_order_manual")
                        else:
                            mode = "DOCK_ALIGN" if order == "DOCK" else "GOTO_TARGET"
                            dst_ship.fleet_order = order
                            dst_ship.fleet_order_target = target_id
                            dst_ship.assist.engage(mode, target_id, max_ticks=0)
                        dst_ship.add_alert(self.tick, "INFO", "fleet_order", f"Delayed C2 order {order} -> {dst_ship.fleet_order_target or 'MANUAL'}")
                        events.append(dst_ship.event(self.tick, "fleet_order_changed", session=payload.get("session"), seat="ops", extra={
                            "order": order, "target_id": dst_ship.fleet_order_target,
                        }))
                    events.append(dst_ship.event(self.tick, "comms_delivered", extra={
                        "comms_id": pkt["id"], "kind": kind, "order": order,
                    }))
            else:
                remaining.append(pkt)
        self.pending_comms = remaining

    def _step_environment(self, events):
        self._step_comms(events)
        self._sync_ephemeris(self.tick * DT)
        living_ships = tuple(self.ships.values())
        for c in self.contacts:
            ai_acc = ZERO
            if c.get("ai_profile"):
                ai_acc, fwd, deploy_cm, pd_salvo = step_npc_contact(
                    c, living_ships, self.contacts, self.projectiles, self.gravity_sources, DT, self.tick,
                    outbound_salvos=self.outbound_salvos,
                    ai_tuning=self.ai_tuning,
                )
                if fwd is not None:
                    c["forward_world"] = list(fwd)
                if deploy_cm and c.get("cm_ammo", 0) > 0:
                    c["cm_ammo"] -= 1
                    c["ai_cm_cooldown"] = 180
                    self.cm_seq += 1
                    self.countermeasures.append({
                        "id": f"npc_cm_{self.cm_seq}",
                        "owner_ship": c["id"],
                        "hostile": bool(c.get("hostile", False)),
                        "faction": "hostile" if c.get("hostile", False) else "alpha",
                        "position_m": list(c["position_m"]),
                        "velocity_mps": [c["velocity_mps"][0] - 8.0, c["velocity_mps"][1] + 12.0, c["velocity_mps"][2]],
                        "ttl": 120,
                        "active": True,
                    })
                    events.append(self.primary_ship.event(self.tick, "cm_deployed", extra={"contact_id": c["id"]}))
                if pd_salvo is not None:
                    intercepted = False
                    for ship in self.ships.values():
                        for s in ship.salvos:
                            if s.get("active", True) and s["id"] == pd_salvo:
                                s["active"] = False
                                c["pd_ammo"] = max(0, c.get("pd_ammo", 0) - 1)
                                c["ai_pd_cooldown"] = 35
                                ship.add_alert(self.tick, "INFO", "escort_pd_intercept", f"{c['id']} intercepted {pd_salvo}")
                                events.append(ship.event(self.tick, "escort_pd_intercept", extra={"contact_id": c["id"], "salvo_id": pd_salvo}))
                                intercepted = True
                                break
                        if intercepted:
                            break
                    if not intercepted:
                        for s in self.outbound_salvos:
                            if s.get("active", True) and s["id"] == pd_salvo:
                                s["active"] = False
                                c["pd_ammo"] = max(0, c.get("pd_ammo", 0) - 1)
                                c["ai_pd_cooldown"] = 35
                                owner_ship = self.ships.get(s.get("owner_ship"), self.primary_ship)
                                ev_name = "npc_pd_intercept" if c.get("hostile", False) else "escort_pd_intercept"
                                owner_ship.add_alert(self.tick, "INFO", ev_name, f"{c['id']} intercepted {pd_salvo}")
                                events.append(owner_ship.event(self.tick, ev_name, extra={"contact_id": c["id"], "salvo_id": pd_salvo}))
                                break
            if c.get("ai_cm_cooldown", 0) > 0:
                c["ai_cm_cooldown"] -= 1
            if c.get("ai_pd_cooldown", 0) > 0:
                c["ai_pd_cooldown"] -= 1
            tb = c.get("thermal_burst")
            if isinstance(tb, dict):
                if int(tb["start_tick"]) <= self.tick <= int(tb["end_tick"]):
                    c["emission"] = float(tb.get("emission", 2.2))
                else:
                    c["emission"] = float(c.get("base_emission", 0.35))

            if c.get("orbit_parent"):
                pass
            elif c.get("gravity_bound", False) and self.gravity_sources:
                pos, vel = verlet_step(
                    tuple(c["position_m"]), tuple(c["velocity_mps"]), ai_acc, self.gravity_sources, DT,
                )
                src = dominant_source(pos, self.gravity_sources)
                if src is not None:
                    r_vec = sub(pos, src.position_m)
                    r = norm(r_vec)
                    if 0.0 < r <= src.radius_m:
                        n_hat = scale(r_vec, 1.0 / r)
                        pos = add(src.position_m, scale(n_hat, src.radius_m + 1.0))
                        vn = dot(vel, n_hat)
                        if vn < 0.0:
                            vel = sub(vel, scale(n_hat, 1.3 * vn))
                c["position_m"] = list(pos)
                c["velocity_mps"] = list(vel)
            else:
                for idx in range(3):
                    c["velocity_mps"][idx] += ai_acc[idx] * DT
                    c["position_m"][idx] += c["velocity_mps"][idx] * DT
        for ship in self.ships.values():
            if ship.docking.berth is not None:
                bc = self._find_contact(ship.docking.berth.id)
                if bc:
                    ship.docking.berth.position_m = tuple(bc["position_m"])
                    ship.docking.berth.velocity_mps = tuple(bc["velocity_mps"])

        # Scheduled faults target primary ship cleanly
        p_ship = self.primary_ship
        for f in self.faults:
            if not f["triggered"] and self.tick >= f["tick"]:
                f["triggered"] = True
                kind = f["kind"]
                if kind == "thermal_spike":
                    p_ship.systems.drive_temp_k += float(f.get("delta_k", 120.0))
                    p_ship.add_alert(self.tick, "WARNING", "thermal_spike", "Drive thermal spike detected; trim burn or purge coolant")
                    events.append(p_ship.event(self.tick, "thermal_spike"))
                elif kind == "hud_trip":
                    p_ship.systems.hud_bus_online = False
                    p_ship.add_alert(self.tick, "WARNING", "hud_trip", "HUD BUS TRIPPED; recover via ShipOS (~)")
                    events.append(p_ship.event(self.tick, "hud_trip"))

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
        step_probes(self.probes, self.tick, DT, self.gravity_sources, self.contacts, self.ships, events)

        # Hostile NPC firing salvos at nearest unoccluded visible living ship
        living = [s for s in self.ships.values() if not s.subsystems.mission_kill()]
        for c in self.contacts:
            subs = c.get("subsystems")
            alive = bool(c.get("hostile")) and not (subs and subs.mission_kill())
            if not alive or not living:
                continue
            target_ship = min(living, key=lambda s: norm(sub(tuple(c["position_m"]), s.motion.position)))
            ir_detect_m = target_ship.sensors.own_ir_detect_range_m(target_ship.systems, target_ship.delivered)
            c_pos = tuple(c["position_m"])
            dist_m = norm(sub(c_pos, target_ship.motion.position))
            los_ok = not self.gravity_sources or segment_occluded_by_gravity(c_pos, target_ship.motion.position, self.gravity_sources) is None
            target_em = ship_emission(target_ship.systems, target_ship.delivered, target_ship.sensors.mode, ping_active=(target_ship.sensors.ping_active_ticks > 0))
            iff_deceived = (
                target_ship.iff_mode in ("MERCHANT", "CUSTOM")
                and not target_ship.iff_compromised
                and not target_ship.systems.jammer_active()
                and dist_m > 1200.0
                and target_em < 1.65
            )
            if los_ok and not iff_deceived and dist_m <= min(2300.0, ir_detect_m):
                if self.hostile_cooldown > 0:
                    self.hostile_cooldown -= 1
                else:
                    pd_ok = not subs or subs.node("pd_turret").status != "DESTROYED"
                    base_cd = 240 if (not subs or subs.node("reactor").status == "NOMINAL") else 360
                    self.hostile_cooldown = max(30, int(round(base_cd * float(self.balance.get("hostile_cooldown_scale", 1.0)))))
                    if pd_ok:
                        self.salvo_seq += 1
                        base_vel = tuple(c["velocity_mps"]) if (c.get("gravity_bound", False) or c.get("ai_profile")) else ZERO
                        vel = add(base_vel, scale(normalize(sub(target_ship.motion.position, c_pos)), 110.0))
                        salvo = {
                            "id": f"salvo_{self.salvo_seq}",
                            "position_m": list(c["position_m"]),
                            "velocity_mps": list(vel),
                            "gravity_bound": bool(c.get("gravity_bound", False)),
                            "active": True,
                        }
                        target_ship.salvos.append(salvo)
                        target_ship.add_alert(self.tick, "WARNING", "incoming_salvo", f"Incoming salvo from {c['id']}")
                        events.append(target_ship.event(self.tick, "incoming_salvo", extra={"salvo_id": salvo["id"]}))

        transferred_to_ships = []
        for ship in self.ships.values():
            for s in ship.salvos:
                if not s["active"]:
                    continue
                owner_s = self.ships.get(s.get("owner_ship"), ship)
                if s.get("variant") == "smart" and ship.subsystems.mission_kill():
                    ret_kind, ret_obj = self._retarget_smart_salvo(s, ship.ship_id, owner_s, events)
                    if ret_kind == "ship":
                        transferred_to_ships.append((ret_obj, dict(s)))
                        s["active"] = False
                        continue
                    if ret_kind == "contact":
                        self.outbound_salvos.append(dict(s))
                        s["active"] = False
                        continue
                if not self._step_salvo(s, ship.motion.position, ship.motion.velocity, ship.ship_id, owner_s, events):
                    continue
                hit_rad = 40.0 if s.get("guided", False) else 35.0
                if norm(sub(tuple(s["position_m"]), ship.motion.position)) <= hit_rad:
                    s["active"] = False
                    if s.get("variant") == "training":
                        ship.add_alert(self.tick, "INFO", "training_threat_missed", f"Training seeker {s['id']} passed without intercept (no damage)")
                        events.append(ship.event(self.tick, "training_threat_missed", extra={"salvo_id": s["id"]}))
                        continue
                    inc_dmg = float(s.get("damage", 0.45))
                    if ship.faction == "alpha":
                        inc_dmg *= float(self.balance.get("incoming_damage_scale", 1.0))
                    hit_lbl = "Missile impact" if s.get("kind") == "missile" else ("Torpedo impact" if s.get("guided", False) else "Salvo hit")
                    was_dead = ship.subsystems.mission_kill()
                    hit_key, hit_node = ship.apply_incoming_hit(
                        self.tick, inc_dmg,
                        targeted=bool(s.get("target_subsystem")),
                        preferred_subsystem=s.get("target_subsystem"),
                        label=hit_lbl, events=events,
                    )
                    if owner_s is not None and owner_s.ship_id != ship.ship_id and hit_key is not None:
                        events.append(owner_s.event(self.tick, "target_subsystem_hit", extra={
                            "target_id": ship.ship_id,
                            "subsystem": hit_key,
                            "status": hit_node["status"],
                            "precision": bool(s.get("precision", False)),
                            "health_after": round(float(hit_node["health"]), 3),
                            "damage": round(inc_dmg, 3),
                        }))
                        if not was_dead and ship.subsystems.mission_kill():
                            kkind = self._kill_kind_for(hit_key)
                            owner_s.add_alert(self.tick, "INFO", "target_neutralized", f"Vessel {ship.ship_id} mission-killed ({hit_key} {hit_node['status']})")
                            events.append(owner_s.event(self.tick, "target_neutralized", extra={
                                "target_id": ship.ship_id,
                                "subsystem": hit_key,
                                "kill_kind": kkind,
                                "position_m": [round(float(x), 2) for x in ship.motion.position],
                                "velocity_mps": [round(float(v), 2) for v in ship.motion.velocity],
                            }))
            ship.salvos[:] = [s for s in ship.salvos if s["active"]]

        for s in list(self.outbound_salvos):
            if not s["active"]:
                continue
            tc = self._find_contact(s.get("target_id"))
            owner_s = self.ships.get(s.get("owner_ship"), self.primary_ship)
            tc_dead = (tc is None) or (not tc.get("hostile")) or (tc.get("subsystems") and tc["subsystems"].mission_kill())
            if s.get("variant") == "smart" and tc_dead:
                ret_kind, ret_obj = self._retarget_smart_salvo(s, s.get("target_id"), owner_s, events)
                if ret_kind == "contact":
                    tc = ret_obj
                elif ret_kind == "ship":
                    transferred_to_ships.append((ret_obj, dict(s)))
                    s["active"] = False
                    continue
            t_pos = tuple(tc["position_m"]) if tc else None
            t_vel = tuple(tc.get("velocity_mps", ZERO)) if tc else ZERO
            if not self._step_salvo(s, t_pos, t_vel, s.get("target_id"), owner_s, events):
                continue
            if tc and tc.get("subsystems") and not tc["subsystems"].mission_kill():
                if norm(sub(tuple(s["position_m"]), t_pos)) <= 42.0:
                    s["active"] = False
                    self._apply_contact_hit(
                        tc, owner_s, float(s.get("damage", 0.60)),
                        targeted=bool(s.get("target_subsystem")),
                        preferred_subsystem=s.get("target_subsystem"),
                        precision=bool(s.get("precision", False)),
                        events=events,
                    )
        self.outbound_salvos = [s for s in self.outbound_salvos if s["active"]]
        for dst_ship, new_s in transferred_to_ships:
            dst_ship.salvos.append(new_s)
            dst_ship.add_alert(self.tick, "WARNING", "incoming_salvo", f"Retargeted smart torpedo from {new_s.get('owner_ship', 'hostile')}")
            events.append(dst_ship.event(self.tick, "incoming_salvo", extra={"salvo_id": new_s["id"]}))

        self._step_projectiles(events)

    def _step_projectiles(self, events):
        for p in self.projectiles:
            if not p["active"]:
                continue
            prev_pos = tuple(p["position_m"])
            if self.gravity_sources:
                new_pos, new_vel = verlet_step(prev_pos, tuple(p["velocity_mps"]), ZERO, self.gravity_sources, DT)
                p["velocity_mps"] = list(new_vel)
            else:
                new_pos = tuple(prev_pos[i] + p["velocity_mps"][i] * DT for i in range(3))
            p["position_m"] = list(new_pos)
            p["ttl"] -= 1
            seg = sub(new_pos, prev_pos)
            seg_sq = dot(seg, seg)
            owner_ship = self.ships.get(p.get("owner_ship"), self.primary_ship)
            owner_faction = p.get("faction", "alpha")

            if self.gravity_sources:
                body = segment_occluded_by_gravity(prev_pos, new_pos, self.gravity_sources)
                if body is not None:
                    p["active"] = False
                    events.append(owner_ship.event(self.tick, "projectile_surface_impact", extra={"slug_id": p["id"], "body_id": body.id}))
                    continue

            if p.get("kind") == "pdc_tracer" or float(p.get("damage", 0.0)) <= 0.0:
                if p["ttl"] <= 0:
                    p["active"] = False
                continue

            hit_done = False
            p_kind = p.get("kind")
            hit_rad = 45.0 if p_kind == "pdc_round" else (48.0 if p_kind == "rocket" else 55.0)
            hit_label = (
                f"PDC strafe ({owner_ship.ship_id})"
                if p_kind == "pdc_round"
                else (f"Rocket impact ({owner_ship.ship_id})" if p_kind == "rocket" else f"Railgun impact ({owner_ship.ship_id})")
            )
            is_targeted = True if p_kind != "rocket" else bool(p.get("target_subsystem"))
            for c in self.contacts:
                subs = c.get("subsystems")
                if not (c.get("hostile") and subs and not subs.mission_kill()):
                    continue
                c_pos = tuple(c["position_m"])
                t = clamp(dot(sub(c_pos, prev_pos), seg) / max(1e-9, seg_sq), 0.0, 1.0)
                if norm(sub(c_pos, add(prev_pos, scale(seg, t)))) <= hit_rad:
                    p["active"] = False
                    hit_done = True
                    self._apply_contact_hit(
                        c, owner_ship, p["damage"], targeted=is_targeted,
                        preferred_subsystem=p.get("target_subsystem"),
                        precision=bool(p.get("precision", False)),
                        events=events,
                    )
                    break

            if not hit_done:
                for target in self.ships.values():
                    if target.ship_id == owner_ship.ship_id or target.faction == owner_faction or target.subsystems.mission_kill():
                        continue
                    t = clamp(dot(sub(target.motion.position, prev_pos), seg) / max(1e-9, seg_sq), 0.0, 1.0)
                    if norm(sub(target.motion.position, add(prev_pos, scale(seg, t)))) <= hit_rad:
                        p["active"] = False
                        hit_key, hit_node = target.apply_incoming_hit(
                            self.tick, p["damage"], targeted=is_targeted,
                            preferred_subsystem=p.get("target_subsystem"),
                            label=hit_label, events=events,
                        )
                        events.append(owner_ship.event(self.tick, "target_subsystem_hit", extra={
                            "target_id": target.ship_id,
                            "subsystem": hit_key,
                            "status": hit_node["status"],
                            "precision": bool(p.get("precision", False)),
                            "health_after": round(float(hit_node["health"]), 3),
                            "damage": round(float(p["damage"]), 3),
                        }))
                        if target.subsystems.mission_kill():
                            kkind = self._kill_kind_for(hit_key)
                            owner_ship.add_alert(self.tick, "INFO", "target_neutralized", f"Vessel {target.ship_id} mission-killed ({hit_key} {hit_node['status']})")
                            events.append(owner_ship.event(self.tick, "target_neutralized", extra={
                                "target_id": target.ship_id,
                                "subsystem": hit_key,
                                "kill_kind": kkind,
                                "position_m": [round(float(x), 2) for x in target.motion.position],
                                "velocity_mps": [round(float(v), 2) for v in target.motion.velocity],
                            }))
                        break

            if p["ttl"] <= 0:
                p["active"] = False
        self.projectiles = [p for p in self.projectiles if p["active"]]

    def _resolve_select_ship(self, session, msg, current_ship, disconnected, backlog):
        ack = {
            "v": VERSION_V2, "type": "ack", "epoch": self.epoch, "session": session,
            "request_type": "select_ship", "seq": msg["seq"], "tick": self.tick,
            "revision": self.tick, "status": "denied", "reason": "",
        }
        if session in disconnected or msg["session"] != session:
            ack["reason"] = "wrong_session"
        elif msg["epoch"] != self.epoch:
            ack["reason"] = "wrong_epoch"
        elif msg["seq"] <= self._shared_sequences.get(session, 0):
            ack["reason"] = "replayed"
        else:
            self._shared_sequences[session] = msg["seq"]
            if msg["seen_tick"] >= self.tick:
                ack["reason"] = "future_tick"
            elif self.tick - 1 - msg["seen_tick"] > 15 * max(1, int(current_ship.sector.cruise_rate)):
                ack["reason"] = "stale_tick"
            elif backlog:
                ack["reason"] = "backlog"
            elif current_ship.pilot.join_token is not None and session not in self._shared_authenticated:
                ack["reason"] = "auth_required"
            elif current_ship.pilot.held_seats(session):
                ack["reason"] = "release_seats_first"
            elif msg["ship_id"] not in self.ships:
                ack["reason"] = "unknown_ship"
            else:
                self.session_ships[session] = msg["ship_id"]
                ack.update(status="accepted", reason="ship_selected")
        return ack

    @staticmethod
    def _extract_select_ship(msg):
        if msg.get("type") == "select_ship":
            return msg
        if msg.get("type") == "shipos":
            line = msg.get("line", "")
            try:
                toks = shlex.split(line.strip())
            except ValueError:
                toks = line.strip().split()
            if len(toks) == 2 and toks[0].lower() == "ship":
                return dict(msg, type="select_ship", ship_id=toks[1])
        return None

    def _step_watch_officers(self, events):
        for ship in self.ships.values():
            def refresh_this(s=ship):
                s.refresh_tracks(self.tick, self.contacts, self.ships.values(), self.countermeasures, self.gravity_sources, probes=self.probes)

            planned = ship.watch_officers.step_plan(self.tick, ship, self)
            for act in planned:
                akind = act["kind"]
                if akind == "engineering":
                    ship.apply_engineering(self.tick, act["action"], act["params"], None, refresh_this)
                elif akind == "ops":
                    ship.apply_ops(self.tick, act["action"], act["params"], None, events, self, refresh_this)
                elif akind == "command":
                    ship.apply_command(self.tick, act["action"], act["params"], None, events, self, refresh_this)
                elif akind == "helm_watch_assist":
                    ship.assist.engage(act["mode"], act.get("target_id"), max_ticks=0)
                events.append(ship.event(self.tick, "watch_officer_action", seat=act["seat"], extra={"summary": act["summary"]}))

    def squadron_state_for(self, viewer_faction, session=None):
        ships_out = []
        ready_total = sum(1 for v in self.session_ready.values() if v)
        for sid, s in self.ships.items():
            seats_map = {}
            doc_map = {}
            for st in s.pilot.enabled_seats:
                if s.pilot.seats.get(st) is not None:
                    seats_map[st] = "HUMAN"
                elif s.watch_officers.is_enabled(st):
                    seats_map[st] = "AI"
                else:
                    seats_map[st] = "OPEN"
                if viewer_faction is None or s.faction == viewer_faction:
                    doc_map[st] = s.watch_officers.doctrine(st)
            ships_out.append({
                "ship_id": sid,
                "hull_id": s.systems.hull_id,
                "role_class": s.systems.role_class,
                "faction": s.faction,
                "enabled_seats": list(s.pilot.enabled_seats),
                "seats": seats_map,
                "doctrines": doc_map,
            })
        return {
            "ships": ships_out,
            "ready_count": ready_total,
            "you_ready": bool(self.session_ready.get(session, False)) if session else False,
        }

    def _find_allied_tether_pair(self, ship_a_id, ship_b_id):
        sa = self.ships.get(ship_a_id)
        sb = self.ships.get(ship_b_id)
        if sa is None or sb is None or sa is sb or sa.faction != sb.faction:
            return None, None
        dist_m = norm(sub(sa.motion.position, sb.motion.position))
        if sa.tether.state == "ATTACHED" and sa.tether.target_id == ship_b_id:
            return sa, dist_m
        if sb.tether.state == "ATTACHED" and sb.tether.target_id == ship_a_id:
            return sb, dist_m
        return None, None

    def connected_allied_partner(self, ship_id):
        s = self.ships.get(ship_id)
        if s is None:
            return None, 0.0
        for other_id in self.ships:
            if other_id == ship_id:
                continue
            holder, dist_m = self._find_allied_tether_pair(ship_id, other_id)
            if holder is not None:
                return other_id, dist_m
        return None, 0.0

    def start_umbilical_transfer(self, donor, target_ship_id, resource, amount=None, *, session=None, events=None):
        if target_ship_id not in self.ships:
            return f"unknown_ship:{target_ship_id}"
        if target_ship_id == donor.ship_id:
            return "cannot_transfer_self"
        recv = self.ships[target_ship_id]
        if recv.faction != donor.faction:
            return "wrong_faction"
        res = str(resource or "").lower()
        if res not in VALID_TRANSFER_RESOURCES:
            return f"unknown_transfer_resource:{resource}"
        holder, dist_m = self._find_allied_tether_pair(donor.ship_id, target_ship_id)
        if holder is None:
            return "tether_not_connected"
        defaults = {"main_fuel": 40.0, "rcs": 12.0, "coolant": 60.0, "rail": 4.0, "torp": 2.0, "spare": 1.0}
        amt = float(amount) if amount is not None else defaults[res]
        if amt <= 0.0:
            return "invalid_transfer_amount"
        self.active_transfers = [
            x for x in self.active_transfers
            if not (x["donor"] == donor.ship_id and x["receiver"] == target_ship_id and x["resource"] == res)
        ]
        self.transfer_seq += 1
        xfer = {
            "id": f"xfer_{self.transfer_seq}",
            "donor": donor.ship_id,
            "receiver": target_ship_id,
            "resource": res,
            "requested": amt,
            "remaining": amt,
            "transferred": 0.0,
            "pulse_ticks": 0,
        }
        self.active_transfers.append(xfer)
        for sh in (donor, recv):
            sh.add_alert(self.tick, "INFO", "transfer_started", f"Umbilical {res.upper()}: {donor.ship_id} -> {recv.ship_id}")
            if isinstance(events, list):
                events.append(sh.event(self.tick, "transfer_started", session=session, extra={
                    "transfer_id": xfer["id"], "donor": donor.ship_id, "receiver": recv.ship_id, "resource": res, "requested": amt,
                }))
        return None

    def abort_umbilical_transfer(self, ship_id, reason="aborted", events=None):
        kept = []
        stopped = []
        for x in self.active_transfers:
            if x["donor"] == ship_id or x["receiver"] == ship_id:
                stopped.append(x)
            else:
                kept.append(x)
        self.active_transfers = kept
        for x in stopped:
            for sid in (x["donor"], x["receiver"]):
                sh = self.ships.get(sid)
                if sh is not None:
                    sh.add_alert(self.tick, "WARNING" if "snap" in reason else "INFO", "transfer_aborted",
                                 f"Umbilical {x['resource'].upper()} halted ({reason})")
                    if isinstance(events, list):
                        events.append(sh.event(self.tick, "transfer_aborted", extra={
                            "transfer_id": x["id"], "resource": x["resource"], "detail": reason,
                        }))
        return len(stopped)

    def _step_transfers(self, events):
        if not self.active_transfers:
            return
        remaining = []
        for x in self.active_transfers:
            donor = self.ships.get(x["donor"])
            recv = self.ships.get(x["receiver"])
            if donor is None or recv is None:
                continue
            holder, dist_m = self._find_allied_tether_pair(x["donor"], x["receiver"])
            if holder is None:
                snapped = donor.tether.state == "SNAPPED" or recv.tether.state == "SNAPPED"
                why = "umbilical_snapped" if snapped else "tether_detached"
                for sh in (donor, recv):
                    sh.add_alert(self.tick, "CRITICAL" if snapped else "INFO", "transfer_aborted",
                                 f"Umbilical {x['resource'].upper()} lost ({why})")
                    events.append(sh.event(self.tick, "transfer_aborted", extra={
                        "transfer_id": x["id"], "resource": x["resource"], "detail": why,
                    }))
                continue
            keep, reason = step_umbilical_transfer(DT, x, donor, recv, dist_m)
            if keep:
                remaining.append(x)
            else:
                ev_kind = "transfer_completed" if reason == "completed" else "transfer_aborted"
                if reason == "completed":
                    self.transfer_completed_count += 1
                for sh in (donor, recv):
                    sh.add_alert(self.tick, "INFO" if reason == "completed" else "WARNING", ev_kind,
                                 f"Umbilical {x['resource'].upper()} {reason} ({x['transferred']:.1f})")
                    events.append(sh.event(self.tick, ev_kind, extra={
                        "transfer_id": x["id"], "resource": x["resource"],
                        "transferred": round(float(x["transferred"]), 3), "detail": reason,
                    }))
        self.active_transfers = remaining

    def transfer_manifold_for(self, ship_id):
        partner, dist_m = self.connected_allied_partner(ship_id)
        active = None
        for x in self.active_transfers:
            if x["donor"] == ship_id or x["receiver"] == ship_id:
                active = {
                    "id": x["id"],
                    "donor": x["donor"],
                    "receiver": x["receiver"],
                    "resource": x["resource"],
                    "requested": round(float(x["requested"]), 2),
                    "remaining": round(float(x["remaining"]), 2),
                    "transferred": round(float(x["transferred"]), 2),
                }
                break
        return {
            "connected_ship": partner,
            "distance_m": round(float(dist_m), 2) if partner else None,
            "active": active,
        }

    def _step_tethers(self):
        for ship in self.ships.values():
            ship.pending_tether_force = ZERO
            ship.precomputed_tether = None
        for ship in self.ships.values():
            tid = ship.tether.target_id
            if not tid:
                continue
            target_ship = self.ships.get(tid)
            if target_ship is ship:
                target_ship = None
            tc = target_ship.as_contact() if target_ship is not None else self.find_entity(tid, exclude_ship=ship.ship_id)
            f_self, ev_tether = ship.tether.step(DT, ship.motion, tc)
            ship.precomputed_tether = (f_self, ev_tether)
            if target_ship is not None and f_self != ZERO and not target_ship.docking.latched:
                target_ship.pending_tether_force = add(target_ship.pending_tether_force, scale(f_self, -1.0))

    def _dispatch_commands(self, commands, disconnected, wall_expired_ships, backlog):
        nl_results = [(s, m) for s, m in commands if m.get("type") == "nl_result"]
        if nl_results:
            commands = [(s, m) for s, m in commands if m.get("type") != "nl_result"]

        def attach_nl(actions_list):
            for sess, res in nl_results:
                if res.get("epoch") != self.epoch:
                    continue
                tship = self.ships.get(res.get("ship_id", self.primary_ship_id))
                if tship is not None:
                    actions_list.append((tship, [{
                        "kind": "nl_result", "session": sess, "seq": res.get("seq"),
                        "prompt": res.get("prompt", ""), "actions": res.get("actions"),
                        "error": res.get("error"), "advisor": res.get("advisor", "nl_bridge"),
                    }]))
            return actions_list

        if len(self.ships) == 1:
            ship = self.primary_ship
            if not any(self._extract_select_ship(m) for _, m in commands):
                acks, events, actions = ship.pilot.resolve(
                    self.tick, commands, disconnected,
                    wall_expired=(ship.ship_id in wall_expired_ships), backlog=backlog,
                    assist_active=(ship.assist.mode != "MANUAL"),
                    docked_latched=ship.docking.latched,
                    cruise_rate=ship.sector.cruise_rate,
                )
                return acks, events, attach_nl([(ship, actions)] if actions else [])
            # Ordered flush when select_ship (or ShipOS `ship <id>`) appears in single-ship commands
            acks, events, actions_by_ship = [], [], []
            buf = []
            first = True
            for session, msg in commands:
                sel = self._extract_select_ship(msg)
                if sel is not None:
                    if buf or first:
                        a, e, act = ship.pilot.resolve(
                            self.tick, buf, disconnected if first else (),
                            wall_expired=(first and ship.ship_id in wall_expired_ships),
                            backlog=(first and backlog),
                            assist_active=(ship.assist.mode != "MANUAL"),
                            docked_latched=ship.docking.latched,
                            cruise_rate=ship.sector.cruise_rate, pop_auth=False,
                        )
                        acks.extend(a); events.extend(e)
                        if act: actions_by_ship.append((ship, act))
                        buf.clear(); first = False
                    acks.append(self._resolve_select_ship(session, sel, ship, disconnected, backlog))
                else:
                    buf.append((session, msg))
            if buf or first:
                a, e, act = ship.pilot.resolve(
                    self.tick, buf, disconnected if first else (),
                    wall_expired=(first and ship.ship_id in wall_expired_ships),
                    backlog=(first and backlog),
                    assist_active=(ship.assist.mode != "MANUAL"),
                    docked_latched=ship.docking.latched,
                    cruise_rate=ship.sector.cruise_rate, pop_auth=False,
                )
                acks.extend(a); events.extend(e)
                if act: actions_by_ship.append((ship, act))
            for sess in disconnected:
                self._shared_sequences.pop(sess, None)
                self._shared_authenticated.discard(sess)
            return acks, events, attach_nl(actions_by_ship)

        # Multi-ship: resolve initial disconnects/expired/backlog once per ship, keeping exact command order across ship switches
        acks = []
        events = []
        actions_by_ship = []
        started = set()

        def flush_ship(sid, buf):
            ship = self.ships[sid]
            is_first = sid not in started
            started.add(sid)
            a, e, act = ship.pilot.resolve(
                self.tick, buf, disconnected if is_first else (),
                wall_expired=(is_first and sid in wall_expired_ships),
                backlog=(is_first and backlog),
                assist_active=(ship.assist.mode != "MANUAL"),
                docked_latched=ship.docking.latched,
                cruise_rate=ship.sector.cruise_rate, pop_auth=False,
            )
            acks.extend(a)
            for ev in e:
                ev.setdefault("ship_id", sid)
                events.append(ev)
            if act:
                actions_by_ship.append((ship, act))

        pending_by_ship = {}
        for session, msg in commands:
            cur_sid = self.peer_ship(session)
            sel = self._extract_select_ship(msg)
            if sel is not None:
                for p_sid in list(pending_by_ship):
                    flush_ship(p_sid, pending_by_ship.pop(p_sid))
                acks.append(self._resolve_select_ship(session, sel, self.ships[cur_sid], disconnected, backlog))
            else:
                pending_by_ship.setdefault(cur_sid, []).append((session, msg))

        for p_sid, p_buf in pending_by_ship.items():
            flush_ship(p_sid, p_buf)
        for sid in self.ships:
            if sid not in started:
                flush_ship(sid, [])
        for sess in disconnected:
            self._shared_sequences.pop(sess, None)
            self._shared_authenticated.discard(sess)
            self.session_ships.pop(sess, None)
            self.session_ready.pop(sess, None)
        return acks, events, attach_nl(actions_by_ship)

    def step(self, commands=(), disconnected=(), *, wall_expired=False, backlog=False):
        self.tick += 1
        for ship in self.ships.values():
            if hasattr(ship.pilot, "tick_had_manual_input"):
                ship.pilot.tick_had_manual_input = False
        env_events = []
        self._step_environment(env_events)
        if self.operation is not None and not self.finished:
            self.operation.check_deadline(self, self.ships[self.operation.active_ship])
        self._refresh_all_tracks(env_events)

        if isinstance(wall_expired, (set, list, tuple)):
            wall_expired_ships = set(wall_expired)
        elif isinstance(wall_expired, dict):
            wall_expired_ships = {k for k, v in wall_expired.items() if v}
        else:
            wall_expired_ships = set(self.ships) if wall_expired else set()

        alerts_before = {sid: len(s.alerts) for sid, s in self.ships.items()}
        acks, pilot_events, actions_by_ship = self._dispatch_commands(commands, disconnected, wall_expired_ships, backlog)
        events = env_events + pilot_events
        ack_lookup = {(a["session"], a["seq"]): a for a in acks}

        for ship, actions in actions_by_ship:
            self._apply_ship_actions(ship, actions, ack_lookup, events)
        for s in disconnected:
            for ship in self.ships.values():
                ship.draft_plans.pop(s, None)

        self._step_watch_officers(events)
        self._step_tethers()
        multi = len(self.ships) > 1
        for sid, ship in self.ships.items():
            ship.step_dynamics(self.tick, self, events, alerts_before[sid], multi_ship=multi)
        self._step_transfers(events)
        self.fleet_c2.step(self.tick, self, events)
        self.narrative.step(self.tick, self.ships, self.contacts, self, events)

        self._evaluate_objective(events)
        return acks, events

    def _apply_ship_actions(self, ship, actions, ack_lookup, events):
        def refresh_this():
            ship.refresh_tracks(self.tick, self.contacts, self.ships.values(), self.countermeasures, self.gravity_sources, probes=self.probes)

        default_target = self.primary_target_id(ship)
        for act in actions:
            kind = act["kind"]
            if kind == "abort_assist":
                if ship.assist.abort(act["reason"]):
                    events.append(ship.event(self.tick, "assist_aborted", extra={"detail": act["reason"]}))
                if act.get("reason") == "cut":
                    self.fleet_c2.on_manual_override(self.tick, ship, events)
            elif kind == "manual_input_takeover":
                if ship.assist.abort("manual_takeover"):
                    events.append(ship.event(self.tick, "manual_takeover", session=ship.pilot.owner, seat="helm"))
                self.fleet_c2.on_manual_override(self.tick, ship, events)
            elif kind == "assist":
                mode = act["mode"].upper()
                target_id = ship.resolve_target_id(mode, act["target_id"], default_target)
                ack = ack_lookup.get((act["session"], act["seq"]))
                if mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
                    tr = ship.tracks.get(target_id)
                    if tr is None or tr.get("lost"):
                        if ack: ack.update(status="denied", reason="target_lost")
                        continue
                cd_s = float(act.get("countdown_s") or 0.0)
                cur_fwd = rotate(ship.motion.q, (1.0, 0.0, 0.0))
                try:
                    ship.assist.engage(mode, target_id, countdown_s=cd_s, current_fwd_world=cur_fwd)
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                    continue
                ev_extra = {"assist_mode": ship.assist.mode, "target_id": target_id}
                if cd_s > 0.0 and ship.assist.mode == "HARD_FLIP_BURN":
                    ev_extra["countdown_s"] = round(cd_s, 2)
                events.append(ship.event(self.tick, "assist_engaged", session=act["session"], seat="helm", extra=ev_extra))
            elif kind == "set_heading":
                ship.assist.engage_heading(act["heading_deg"], act["pitch_deg"], act.get("roll_deg", 0.0))
                events.append(ship.event(self.tick, "heading_commanded", session=act["session"], seat="helm", extra={
                    "heading_deg": ship.assist.commanded_heading["heading_deg"],
                    "pitch_deg": ship.assist.commanded_heading["pitch_deg"],
                }))
            elif kind == "plot_course":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.apply_course_action(self.tick, act["session"], act, events, gravity_sources=self.gravity_sources)
                if err and ack:
                    ack.update(status="denied", reason=err)
            elif kind == "plot_course_exec":
                ack = ack_lookup.get((act["session"], act["seq"]))
                if ship.assist.plotted_course is None:
                    if ack: ack.update(status="denied", reason="no_plotted_course")
                else:
                    pc = ship.assist.plotted_course
                    err = ship.apply_course_action(self.tick, act["session"], {
                        "destination": pc.get("destination_m"),
                        "target_id": pc.get("target_id"),
                        "via": pc.get("via_waypoints_m", []),
                        "max_throttle": pc.get("max_throttle", 1.0),
                        "arrival_mode": pc.get("arrival_mode", "RENDEZVOUS"),
                        "execute": True,
                    }, events, gravity_sources=self.gravity_sources)
                    if err and ack:
                        ack.update(status="denied", reason=err)
            elif kind in ("plot_course_addwpt", "plot_course_avoid", "plot_course_clearwpt"):
                ack = ack_lookup.get((act["session"], act["seq"]))
                if ship.assist.plotted_course is None:
                    if ack: ack.update(status="denied", reason="no_plotted_course")
                else:
                    pc = ship.assist.plotted_course
                    vias = list(pc.get("via_waypoints_m", []))
                    err = None
                    if kind == "plot_course_addwpt":
                        if len(vias) >= 4:
                            err = "max_waypoints"
                        else:
                            vias.append(act["waypoint"])
                    elif kind == "plot_course_avoid":
                        sugg = pc.get("suggested_via_m")
                        if not sugg:
                            err = "no_hazard"
                        elif len(vias) >= 4:
                            err = "max_waypoints"
                        else:
                            vias.append(sugg)
                    else:
                        vias = []
                    if err is None:
                        err = ship.apply_course_action(self.tick, act["session"], {
                            "destination": None if pc.get("target_id") else pc.get("destination_m"),
                            "target_id": pc.get("target_id"),
                            "via": vias,
                            "max_throttle": pc.get("max_throttle", 1.0),
                            "arrival_mode": pc.get("arrival_mode", "RENDEZVOUS"),
                            "execute": False,
                        }, events, gravity_sources=self.gravity_sources)
                    if err and ack:
                        ack.update(status="denied", reason=err)
            elif kind == "fire":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.fire_forward_railgun(self.tick, act["session"], "helm", events, self)
                if err and ack: ack.update(status="denied", reason=err)
            elif kind == "engineering":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.apply_engineering(self.tick, act["action"], act["params"], act["session"], refresh_this)
                if err:
                    if ack: ack.update(status="denied", reason=err)
                else:
                    events.append(ship.event(self.tick, "engineering_change", session=act["session"], seat="engineering", extra={"action": act["action"]}))
            elif kind == "ops":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.apply_ops(self.tick, act["action"], act["params"], act["session"], events, self, refresh_this)
                if err:
                    if ack: ack.update(status="denied", reason=err)
                else:
                    events.append(ship.event(self.tick, "policy_change", session=act["session"], seat="ops", extra={"action": act["action"]}))
            elif kind == "command":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.apply_command(self.tick, act["action"], act["params"], act["session"], events, self, refresh_this)
                if err:
                    if ack: ack.update(status="denied", reason=err)
                else:
                    events.append(ship.event(self.tick, "command_action", session=act["session"], seat="command", extra={"action": act["action"]}))
            elif kind == "watch_officer":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    res = ship.watch_officers.configure(act["seat"], act["enabled"], act.get("doctrine"))
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    mode_s = f"ON ({res['doctrine']})" if res["enabled"] else "OFF"
                    ship.add_alert(self.tick, "INFO", "watch_officer", f"Watch-Officer {act['seat'].upper()} -> {mode_s}")
                    events.append(ship.event(self.tick, "watch_officer_changed", session=act["session"], extra={
                        "target_seat": act["seat"], "enabled": res["enabled"], "doctrine": res["doctrine"],
                    }))
            elif kind == "lobby_ready":
                self.session_ready[act["session"]] = bool(act["ready"])
                events.append(ship.event(self.tick, "lobby_ready_changed", session=act["session"], extra={
                    "ready": bool(act["ready"]), "visibility": "global",
                }))
            elif kind == "c2_order":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self.fleet_c2.issue_order(self.tick, ship, act["session"], act["seat"], act["payload"], self, events)
                if err and ack:
                    ack.update(status="denied", reason=err)
            elif kind == "c2_response":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self.fleet_c2.respond(self.tick, ship, act["session"], act["seat"], act["order_id"], act["decision"], self, events)
                if err and ack:
                    ack.update(status="denied", reason=err)
            elif kind == "hail_reply":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self.narrative.apply_hail_reply(
                    self.tick, ship, act["session"], act["seat"], act["hail_id"], act["choice"], self, events
                )
                if err and ack:
                    ack.update(status="denied", reason=err)
            elif kind in ("tactical", "tactical_status"):
                ack = ack_lookup.get((act["session"], act["seq"]))
                if self.operation is None:
                    if ack:
                        ack.update(status="denied", reason="no_tactical_watch")
                    continue
                if kind == "tactical":
                    error = self.operation.request(self, ship, act, events)
                    if error:
                        if ack:
                            ack.update(status="denied", reason=error)
                        continue
                if kind == "tactical_status" or (ack and ack["request_type"] == "shipos"):
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"],
                                             extra={"seq": act["seq"], "text": self.operation.report(self, ship)}))
            elif kind == "shakedown":
                ack = ack_lookup.get((act["session"], act["seq"]))
                s_act = str(act.get("action", "")).lower()
                if s_act == "hud_reset":
                    ship.systems.hud_bus_online = True
                    ship.add_alert(self.tick, "INFO", "hud_restored", "Primary HUD bus restored online")
                    events.append(ship.event(self.tick, "engineering_change", session=act["session"], extra={"action": "hud_reset"}))
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": "HUD BUS ONLINE"}))
                elif self.shakedown is None:
                    if ack: ack.update(status="denied", reason="not_shakedown")
                elif s_act == "skip_gate":
                    skipped = self.shakedown.skip_gate(ship, self.tick)
                    ship.add_alert(self.tick, "INFO", "shakedown_skip", f"Shakedown gate {skipped} skipped -> {self.shakedown.active_gate['id']}")
                    events.append(ship.event(self.tick, "shakedown_action", session=act["session"], extra={"action": "skip_gate", "gate_id": skipped}))
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": f"SHAKEDOWN SKIPPED {skipped} -> {self.shakedown.active_gate['id']}"}))
                elif s_act == "replay_gate":
                    replayed = self.shakedown.replay_gate(ship, self.tick)
                    ship.add_alert(self.tick, "INFO", "shakedown_replay", f"Shakedown gate {replayed} reset for replay")
                    events.append(ship.event(self.tick, "shakedown_action", session=act["session"], extra={"action": "replay_gate", "gate_id": replayed}))
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": f"SHAKEDOWN REPLAY {replayed}"}))
                elif s_act == "ack_cal":
                    self.shakedown.ack_calibration()
                    events.append(ship.event(self.tick, "shakedown_action", session=act["session"], extra={"action": "ack_cal", "gate_id": self.shakedown.active_gate["id"]}))
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": "SHAKEDOWN OPTICS CALIBRATION ACKNOWLEDGED"}))
                elif s_act == "set_mode":
                    try:
                        new_mode = self.shakedown.set_mode(act.get("mode", "CADET"))
                    except ValueError as err:
                        if ack: ack.update(status="denied", reason=str(err))
                    else:
                        ship.add_alert(self.tick, "INFO", "shakedown_mode", f"Shakedown mode -> {new_mode} (HUD TIER {self.shakedown.hud_tier()})")
                        events.append(ship.event(self.tick, "shakedown_action", session=act["session"], extra={"action": "set_mode", "mode": new_mode}))
                        events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": f"SHAKEDOWN MODE -> {new_mode} (HUD TIER {self.shakedown.hud_tier()})"}))
                else:
                    if ack: ack.update(status="denied", reason="unknown_shakedown_action")
            elif kind == "cic_pin":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err, res_pin = ship.apply_cic_pin(self.tick, act.get("seat", "helm"), act.get("payload", {}))
                if err:
                    if ack: ack.update(status="denied", reason=err)
                else:
                    events.append(ship.event(
                        self.tick, "cic_pin_changed", session=act["session"], seat=act.get("seat", "helm"),
                        extra={"pin": res_pin, "count": len(ship.cic_pins)},
                    ))
                    p_act = str(act.get("payload", {}).get("action", "")).lower()
                    reply_txt = (
                        f"CIC PIN ADDED: {res_pin['id']} [{res_pin['kind']}] {res_pin['label']}"
                        if p_act == "add"
                        else ("CIC PINS CLEARED" if p_act == "clear" else f"CIC PIN REMOVED: {res_pin['pin_id']}")
                    )
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": reply_txt}))
            elif kind == "seat_claimed":
                c_seat = act["seat"]
                prior = ship.watch_officers.on_human_claim(c_seat)
                if c_seat == "helm" and ship.fleet_order == "MANUAL":
                    ship.assist.abort("human_claim")
                if prior:
                    ship.add_alert(self.tick, "INFO", "watch_officer_yielded", f"{c_seat.upper()} Watch-Officer yielded to human")
                    events.append(ship.event(self.tick, "watch_officer_yielded", session=act["session"], seat=c_seat, extra={"doctrine": prior}))
            elif kind == "dock_latch":
                ack = ack_lookup.get((act["session"], act["seq"]))
                ok, reason = ship.docking.try_latch(ship.motion)
                if not ok:
                    if ack: ack.update(status="denied", reason=reason)
                else:
                    ship.pilot.latch(self.tick, "docked_latched")
                    ship.assist.abort("docked_latched")
                    events.append(ship.event(self.tick, "docked_latched", session=act["session"], seat="helm"))
            elif kind == "undock":
                ack = ack_lookup.get((act["session"], act["seq"]))
                ok, reason = ship.docking.undock()
                if not ok:
                    if ack: ack.update(status="denied", reason=reason)
                else:
                    ship.pilot.latch(self.tick, "cut")
                    events.append(ship.event(self.tick, "undocked", session=act["session"], seat="helm"))
            elif kind == "sas":
                ship.systems.sas_enabled = bool(act["enabled"])
                events.append(ship.event(self.tick, "sas_changed", session=act["session"], seat="helm", extra={"sas_enabled": ship.systems.sas_enabled}))
            elif kind == "tether":
                ack = ack_lookup.get((act["session"], act["seq"]))
                t_seat = act.get("seat", "helm")
                if act["action"] == "attach":
                    if ship.systems.hardpoints.get("tether_winch", 1) < 1:
                        ok, reason = False, "no_tether_winch"
                    else:
                        from .scale_registry import tether_attach_range_m
                        tid = act.get("target_id") or default_target
                        target_s = self.ships.get(tid)
                        restriction = (self.operation.line_error(ship, tid)
                                       if hasattr(self.operation, "line_error") else None)
                        eff_max_r = 85.0
                        if restriction:
                            ok, reason = False, restriction
                        elif target_s is not None and target_s.faction == ship.faction and target_s is not ship:
                            tgt_c = target_s.as_contact()
                            eff_max_r = tether_attach_range_m(
                                ship.systems.hull_id, tid, tgt_c, base_range_m=110.0, surface_clearance_m=55.0
                            )
                            ok, reason = ship.tether.try_attach(ship.motion, tgt_c, max_range_m=eff_max_r, max_speed_mps=1.2)
                        else:
                            tgt_c = self.find_entity(tid, exclude_ship=ship.ship_id)
                            eff_max_r = tether_attach_range_m(
                                ship.systems.hull_id, tid or "", tgt_c, base_range_m=85.0, surface_clearance_m=45.0
                            )
                            ok, reason = ship.tether.try_attach(ship.motion, tgt_c, max_range_m=eff_max_r)
                        if not ok and ack and reason == "out_of_tether_range":
                            ack["max_range_m"] = eff_max_r
                elif act["action"] in ("reel", "payout", "hold"):
                    if ship.systems.hardpoints.get("tether_winch", 1) < 1:
                        ok, reason = False, "no_tether_winch"
                    else:
                        ok, reason = ship.tether.set_spool(act["action"])
                else:
                    ok, reason = ship.tether.detach()
                    if ok:
                        self.abort_umbilical_transfer(ship.ship_id, reason="tether_detached", events=events)
                if not ok:
                    if ack: ack.update(status="denied", reason=reason)
                else:
                    events.append(ship.event(self.tick, reason, session=act["session"], seat=t_seat, extra={
                        "target_id": ship.tether.target_id,
                        "spool_mode": ship.tether.spool_mode,
                        "rest_length_m": round(ship.tether.rest_length_m, 3),
                    }))
            elif kind == "cruise_skip":
                ack = ack_lookup.get((act["session"], act["seq"]))
                has_input = (ship.pilot.throttle > 0.0 or any(ship.pilot.translation) or any(ship.pilot.rate))
                try:
                    res = ship.sector.set_cruise_rate(act["rate"], ship.systems, ship.assist, ship.docking, ship.salvos, ship.tracks, has_input)
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    rate_val, deny_reason = res if isinstance(res, tuple) else (res, None)
                    if deny_reason:
                        if ack: ack.update(status="denied", reason=deny_reason)
                    else:
                        events.append(ship.event(self.tick, "cruise_changed", session=act["session"], seat="helm", extra={"cruise_rate": rate_val}))
            elif kind == "service":
                ack = ack_lookup.get((act["session"], act["seq"]))
                s_act = str(act["action"]).lower()
                if s_act == "transfer":
                    pr = act.get("params") or {}
                    err = self.start_umbilical_transfer(
                        ship, pr.get("target_ship"), pr.get("resource"), pr.get("amount"),
                        session=act["session"], events=events,
                    )
                    if err and ack:
                        ack.update(status="denied", reason=err)
                elif s_act == "abort_transfer":
                    if self.abort_umbilical_transfer(ship.ship_id, reason="aborted_by_crew", events=events) == 0:
                        if ack: ack.update(status="denied", reason="no_active_transfer")
                else:
                    try:
                        svc = ship.sector.start_service(act["action"], ship.docking)
                    except ValueError as err:
                        if ack: ack.update(status="denied", reason=str(err))
                    else:
                        events.append(ship.event(self.tick, "service_started", session=act["session"], seat=act["seat"], extra={"service": svc["kind"]}))
            elif kind == "select_berth":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    bid = ship.sector.select_berth(act["berth_id"], self.contacts, ship.docking)
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    events.append(ship.event(self.tick, "berth_selected", session=act["session"], seat="helm", extra={"berth_id": bid}))
            elif kind == "contract":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    c = ship.sector.accept_contract(act["contract_id"], self.tick)
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    events.append(ship.event(self.tick, "contract_accepted", session=act["session"], seat="helm", extra={"contract_id": c["id"]}))
            elif kind == "sector_save":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    ckpt = self.export_checkpoint()
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    if self.sector_save_path:
                        Path(self.sector_save_path).write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
                    events.append(ship.event(self.tick, "sector_saved", session=act["session"], extra={"tick": self.tick}))
            elif kind == "theater_jump":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = self.jump_sector(ship, act["sector_id"], act["session"], events)
                if err and ack:
                    ack.update(status="denied", reason=err)
            elif kind == "loadout":
                ack = ack_lookup.get((act["session"], act["seq"]))
                err = ship.apply_drydock_loadout(act["loadout_id"])
                if err:
                    if ack: ack.update(status="denied", reason=err)
                else:
                    ship.add_alert(self.tick, "INFO", "loadout_installed", f"Drydock loadout -> {ship.systems.loadout_id.upper()} ({ship.systems.mass_kg:.0f}kg)")
                    events.append(ship.event(
                        self.tick,
                        "loadout_installed",
                        session=act["session"],
                        seat=act["seat"],
                        extra={"loadout_id": ship.systems.loadout_id, "dry_mass_kg": ship.systems.dry_mass_kg},
                    ))
            elif kind == "shipos_theater":
                gates = self.transit_gates_for(ship)
                gstr = ", ".join(
                    f"{g['dest_sector']}({g['range_m']:.0f}m{' [READY]' if g['in_corridor'] else ''})"
                    for g in gates
                ) or "none"
                txt = f"SECTOR {self.sector_id.upper()} ({self.sector_title}) | JUMPS {self.sector_jumps} | HULL {ship.systems.hull_id} [{ship.systems.loadout_id}] | CREDITS {ship.sector.credits} | GATES: {gstr}"
                events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": txt}))
            elif kind == "alert_ack":
                tgt = act["target"]
                for a in ship.alerts:
                    if tgt == "all" or a["id"] == tgt:
                        a["acked"] = True
            elif kind == "shipos_help":
                events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": HELP_TEXT}))
            elif kind == "shipos_status":
                events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": format_status(self.snapshot_for(ship.ship_id))}))
            elif kind == "shipos_alerts":
                lines = [f"[{a['id']}] {a['severity']} {a['code']}: {a['text']} ({'ACK' if a['acked'] else 'NEW'})" for a in ship.alerts]
                events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={"seq": act["seq"], "text": "\n".join(lines) if lines else "No active alerts"}))
            elif kind == "eng_claimed":
                yielded = ship.eng_standby.yield_on_human_claim()
                if yielded:
                    ship.add_alert(self.tick, "INFO", "eng_standby_yielded", f"Standby {yielded} yielded to Engineering")
                    events.append(ship.event(self.tick, "eng_standby_yielded", session=act["session"], seat="engineering", extra={"previous": yielded}))
            elif kind == "eng_policy":
                ack = ack_lookup.get((act["session"], act["seq"]))
                try:
                    pol = ship.eng_standby.set_policy(act["policy"], act["seat"])
                except ValueError as err:
                    if ack: ack.update(status="denied", reason=str(err))
                else:
                    events.append(ship.event(self.tick, "eng_policy_changed", session=act["session"], seat=act["seat"], extra={"eng_policy": pol}))
            elif kind == "chat":
                ship.chat_seq += 1
                entry = {"id": ship.chat_seq, "tick": self.tick, "session": act["session"], "seat": act["seat"], "text": act["text"]}
                ship.chat_log.append(entry)
                if len(ship.chat_log) > 24:
                    ship.chat_log.pop(0)
                events.append(ship.event(self.tick, "chat", session=act["session"], seat=act["seat"], extra={"text": act["text"]}))
                if self.comms_delay:
                    peers = [
                        other.ship_id for other in self.ships.values()
                        if other.ship_id != ship.ship_id and other.faction == ship.faction
                    ]
                    if peers:
                        for dst_id in peers:
                            self.enqueue_comms(
                                "chat",
                                ship.ship_id,
                                dst_id,
                                {"session": act["session"], "seat": act["seat"], "text": act["text"]},
                                summary=f"CHAT -> {dst_id.upper()}",
                                events=events,
                            )
                    elif ship.sector.berth_ids:
                        dst_id = ship.docking.berth.id if ship.docking.berth else ship.sector.berth_ids[0]
                        self.enqueue_comms(
                            "relay_chat",
                            ship.ship_id,
                            dst_id,
                            {"session": act["session"], "seat": act["seat"], "text": act["text"]},
                            summary=f"RELAY -> {dst_id.upper()}",
                            events=events,
                        )
            elif kind == "phrase_draft":
                ack = ack_lookup.get((act["session"], act["seq"]))
                line = act["line"]
                if not isinstance(line, str) or not line.strip() or len(line) > 256:
                    if ack: ack.update(status="denied", reason="invalid_phrase_length")
                elif self.defer_async_nl and (act.get("use_nl") or self.translator is not None):
                    self.pending_nl_jobs.append({
                        "ship_id": ship.ship_id,
                        "session": act["session"],
                        "seq": act["seq"],
                        "prompt": line.strip(),
                        "context": summarize_bridge_context(self.snapshot_for(ship.ship_id)),
                    })
                    events.append(ship.event(self.tick, "shipos_reply", session=act["session"], extra={
                        "seq": act["seq"], "text": "nl_bridge: querying local advisor...",
                    }))
                else:
                    try:
                        draft = translate_intent(
                            ship.draft_seq + 1, line, ship.pilot.held_seats(act["session"]), ship.systems,
                            context=summarize_bridge_context(self.snapshot_for(ship.ship_id)), translator=self.translator,
                        )
                    except ValueError as err:
                        if ack: ack.update(status="denied", reason=str(err))
                    else:
                        self._store_draft(ship, act["session"], act["seq"], draft, events)
            elif kind == "nl_result":
                sess = act["session"]
                if act.get("error"):
                    events.append(ship.event(self.tick, "shipos_reply", session=sess, extra={
                        "seq": act.get("seq"), "text": f"nl_bridge refused/unavailable: {act['error']}",
                    }))
                else:
                    try:
                        validated = validate_translator_actions(act.get("actions"))
                        draft = build_plan_from_actions(
                            ship.draft_seq + 1, act["prompt"], validated,
                            ship.pilot.held_seats(sess), ship.systems,
                            advisor=act.get("advisor") or "nl_bridge",
                        )
                    except ValueError as err:
                        events.append(ship.event(self.tick, "shipos_reply", session=sess, extra={
                            "seq": act.get("seq"), "text": f"nl_bridge rejected proposal: {err}",
                        }))
                    else:
                        self._store_draft(ship, sess, act.get("seq"), draft, events)
            elif kind == "phrase_confirm":
                ack = ack_lookup.get((act["session"], act["seq"]))
                sess = act["session"]
                draft = ship.draft_plans.get(sess)
                want_id = act.get("draft_id")
                if draft is None or (want_id is not None and draft["draft_id"] != want_id):
                    if ack: ack.update(status="denied", reason="no_active_draft")
                elif not act["accept"]:
                    ship.draft_plans.pop(sess, None)
                    if ship.last_draft and ship.last_draft["draft_id"] == draft["draft_id"]:
                        ship.last_draft = None
                    events.append(ship.event(self.tick, "shipos_reply", session=sess, extra={"seq": act["seq"], "text": f"DRAFT #{draft['draft_id']} cancelled"}))
                else:
                    err = ship.execute_draft(self.tick, sess, draft, events, self, default_target, refresh_this)
                    if err:
                        if ack: ack.update(status="denied", reason=err)
                    else:
                        ship.draft_plans.pop(sess, None)
                        if ship.last_draft and ship.last_draft["draft_id"] == draft["draft_id"]:
                            ship.last_draft = None
                        events.append(ship.event(self.tick, "shipos_reply", session=sess, extra={"seq": act["seq"], "text": f"EXECUTED #{draft['draft_id']}: {draft['summary']}"}))

    def _store_draft(self, ship, session, seq, draft, events):
        ship.draft_seq += 1
        ship.draft_plans[session] = draft
        ship.last_draft = draft
        req_str = ", ".join(draft["required_seats"]) if draft["required_seats"] else "none"
        blk = f" | MISSING SEATS: {', '.join(draft['blocked_seats'])}" if draft["blocked_seats"] else ""
        reply_txt = (
            f"DRAFT #{draft['draft_id']}: {draft['summary']}\n"
            f"SEATS [{req_str}] | {draft['impact']}{blk}\n"
            "Confirm with [ENTER] / `confirm` or cancel with [ESC] / `cancel`"
        )
        events.append(ship.event(self.tick, "shipos_reply", session=session, extra={
            "seq": seq, "text": reply_txt, "draft_id": draft["draft_id"],
        }))

    def _campaign_condition_met(self, cond, p_ship):
        kind = cond["kind"]
        if kind == "dock_berth":
            bid = cond.get("berth_id")
            tether_req = cond.get("tether_target_id")
            for s in self.ships.values():
                if s.docking.latched and s.docking.berth and (not bid or s.docking.berth.id == bid):
                    if tether_req and not (s.tether.state == "ATTACHED" and s.tether.target_id == tether_req):
                        continue
                    return True
            if tether_req and bid:
                berth_c = self._find_contact(bid)
                tgt_c = self._find_contact(tether_req)
                if berth_c and tgt_c and norm(sub(tuple(tgt_c["position_m"]), tuple(berth_c["position_m"]))) <= 250.0:
                    return any(s.docking.latched and s.docking.berth and s.docking.berth.id == bid for s in self.ships.values())
            return False
        if kind == "neutralize_contacts":
            cids = cond.get("contact_ids") or ()
            if not cids:
                return False
            allow_pacified = bool(cond.get("allow_pacified", False))
            for cid in cids:
                c = self._find_contact(cid)
                if c is None:
                    continue
                if allow_pacified and not c.get("hostile", False):
                    continue
                subs = c.get("subsystems")
                if not (subs and subs.mission_kill()):
                    return False
            return True
        if kind == "dwell_target":
            c = self._find_contact(cond["target_id"])
            if c is None:
                return False
            dist_m, speed_mps, _ = p_ship.motion.relative(tuple(c["position_m"]), tuple(c.get("velocity_mps", ZERO)))
            if dist_m <= float(cond.get("radius_m", 120.0)) and speed_mps < float(cond.get("speed_mps", 5.0)):
                p_ship.dwell_ticks += 1
            else:
                p_ship.dwell_ticks = 0
            return p_ship.dwell_ticks >= int(cond.get("dwell_ticks", 60))
        if kind == "tether_contact":
            tid = cond["target_id"]
            return any(s.tether.state == "ATTACHED" and s.tether.target_id == tid for s in self.ships.values())
        if kind == "recover_black_box":
            return str(cond["black_box_id"]) in self.narrative.recovered_black_boxes
        if kind == "transfer_completed":
            return self.transfer_completed_count >= int(cond.get("min_count", 1))
        if kind == "flag_set":
            return bool(self.narrative.flags.get(str(cond["flag"])))
        if kind == "survive_ticks":
            return self.tick >= int(cond["ticks"])
        return False

    def _evaluate_campaign_mission(self, obj, p_ship):
        if self.narrative.pending_outcome:
            self.finished = True
            self.outcome = self.narrative.pending_outcome
            return
        fail_cfg = obj.get("failure_conditions") or {}
        if fail_cfg.get("fail_if_all_ships_lost", True) and all(s.subsystems.mission_kill() for s in self.ships.values()):
            self.finished = True
            self.outcome = "DEFEAT"
            return
        for fflag in fail_cfg.get("fail_on_flags", ()):
            if self.narrative.flags.get(str(fflag)):
                self.finished = True
                self.outcome = "FAILED"
                return
        if fail_cfg.get("fail_on_flag") and self.narrative.flags.get(str(fail_cfg["fail_on_flag"])):
            self.finished = True
            self.outcome = "FAILED"
            return
        if "deadline_s" in fail_cfg and self.tick * DT > float(fail_cfg["deadline_s"]):
            self.finished = True
            self.outcome = "FAILED_DEADLINE"
            return
        vcs = obj.get("victory_conditions") or ()
        mode = str(obj.get("victory_mode", "any")).lower()
        results = [self._campaign_condition_met(vc, p_ship) for vc in vcs]
        won = all(results) if mode == "all" else any(results)
        if won:
            self.finished = True
            self.outcome = str(obj.get("victory_outcome", "VICTORY"))

    def _evaluate_objective(self, events):
        if self.finished:
            return
        obj = self.manifest["objective"]
        otype = obj["type"]
        p_ship = self.primary_ship
        if self.operation is not None:
            self.operation.step(self, events)
            if self.operation.outcome:
                self.finished = True
                self.outcome = self.operation.outcome
        elif otype in ("beacon_dwell", "rescue_hold"):
            c = self._find_contact(obj["target_id"])
            dist_m, speed_mps, _ = p_ship.motion.relative(tuple(c["position_m"]), tuple(c["velocity_mps"]))
            if dist_m <= obj["radius_m"] and speed_mps < obj["speed_mps"]:
                p_ship.dwell_ticks += 1
            else:
                p_ship.dwell_ticks = 0
            if p_ship.dwell_ticks >= obj["dwell_ticks"]:
                self.finished = True
                self.outcome = "RESCUED" if otype == "rescue_hold" else "COMPLETE"
            elif otype == "rescue_hold" and self.tick * DT > float(obj["deadline_s"]):
                self.finished = True
                self.outcome = "FAILED_DEADLINE"
        elif otype == "dock_or_abort":
            if p_ship.docking.latched:
                self.finished = True
                self.outcome = "DOCKED"
            else:
                ab = self._find_contact(obj["abort_id"])
                dist_m, speed_mps, _ = p_ship.motion.relative(tuple(ab["position_m"]), tuple(ab["velocity_mps"]))
                if dist_m <= obj["abort_radius_m"] and speed_mps < obj["abort_speed_mps"]:
                    p_ship.dwell_ticks += 1
                else:
                    p_ship.dwell_ticks = 0
                if p_ship.dwell_ticks >= obj["dwell_ticks"]:
                    self.finished = True
                    self.outcome = "ABORTED_SAFE"
        elif otype == "encounter_survive_or_neutralize":
            hostile = self._find_contact(obj["hostile_id"])
            safe = self._find_contact(obj["safe_id"])
            dist_m, speed_mps, _ = p_ship.motion.relative(tuple(safe["position_m"]), tuple(safe["velocity_mps"]))
            if dist_m <= obj["safe_radius_m"] and speed_mps < obj["safe_speed_mps"]:
                p_ship.dwell_ticks += 1
            else:
                p_ship.dwell_ticks = 0
            h_subs = hostile.get("subsystems") if hostile else None
            neutralized = bool(h_subs and h_subs.mission_kill())
            if neutralized or p_ship.dwell_ticks >= obj["dwell_ticks"]:
                self.finished = True
                self.outcome = "VICTORY"
            elif p_ship.subsystems.mission_kill():
                self.finished = True
                self.outcome = "DEFEAT"
        elif otype == "fleet_coop":
            hostile = self._find_contact(obj.get("hostile_id")) if obj.get("hostile_id") else None
            h_subs = hostile.get("subsystems") if hostile else None
            neutralized = bool(h_subs and h_subs.mission_kill())
            all_lost = all(s.subsystems.mission_kill() for s in self.ships.values())
            if all_lost:
                self.finished = True
                self.outcome = "DEFEAT"
            elif neutralized or (obj.get("berth_id") and any(s.docking.latched and s.docking.berth and s.docking.berth.id == obj["berth_id"] for s in self.ships.values())):
                self.finished = True
                self.outcome = "VICTORY"
        elif otype == "fleet_skirmish":
            alive_factions = sorted({s.faction for s in self.ships.values() if not s.subsystems.mission_kill()})
            if len(alive_factions) == 1:
                self.finished = True
                self.outcome = f"VICTORY_{alive_factions[0].upper()}"
            elif not alive_factions:
                self.finished = True
                self.outcome = "DRAW"
        elif otype == "campaign_mission":
            self._evaluate_campaign_mission(obj, p_ship)
        elif otype == "ship_shakedown" and self.shakedown is not None:
            tgt_id = self.shakedown.active_target_id
            tc = self._find_contact(tgt_id)
            t_pos = tuple(tc["position_m"]) if tc is not None else ZERO
            t_vel = tuple(tc.get("velocity_mps", ZERO)) if tc is not None else ZERO
            ng = compute_nav_guidance(
                p_ship.motion,
                p_ship.systems,
                t_pos,
                t_vel,
                p_ship.tracks,
                delivered=p_ship.delivered,
                docked=bool(p_ship.docking.latched),
                dt=DT,
                target_id=tgt_id,
            )
            self.shakedown.step(self.tick, p_ship, self.contacts, ng, events)
            if self.shakedown.completed:
                self.finished = True
                self.outcome = "CERTIFIED"

        if not self.finished:
            self._check_stranded_fuel_loss(obj, p_ship)

        if self.finished:
            self.debrief = {
                "outcome": self.outcome,
                "finish_tick": self.tick,
                "sim_time_s": self.tick * DT,
                "main_fuel_remaining_kg": round(p_ship.systems.main_fuel_kg, 2),
                "rcs_fuel_remaining_kg": round(p_ship.systems.rcs_fuel_kg, 2),
                "drive_temp_k": round(p_ship.systems.drive_temp_k, 1),
                "crew_changes": list(p_ship.crew_changes[-16:]),
            }
            if self.operation is not None:
                self.debrief["tactical"] = self.operation.receipt()
            events.append(p_ship.event(self.tick, "finished", session=p_ship.pilot.owner,
                                       extra={"outcome": self.outcome, "visibility": "global"}))

    def export_checkpoint(self, *, continuous=False):
        """Serialize deterministic state; enforces S8 dock/rest guard unless continuous=True or continuous_save enabled."""
        allow_cont = bool(continuous or self.manifest.get("continuous_save", False))
        if not allow_cont:
            for s in self.ships.values():
                if not s.docking.latched and (s.pilot.armed or norm(s.motion.velocity) > 1.0):
                    raise ValueError("checkpoint_requires_dock_or_safe_rest")
        p_state = self.primary_ship.export_state(continuous=allow_cont)
        ckpt = {
            **p_state,
            "version": 2 if (allow_cont or len(self.ships) > 1 or self.theater_enabled) else 1,
            "continuous": allow_cont,
            "scenario_id": self.fixture,
            "loadout_id": self.primary_ship.systems.loadout_id,
            "theater_enabled": self.theater_enabled,
            "sector_id": self.sector_id,
            "sector_jumps": self.sector_jumps,
            "theater_cache": dict(self.theater_cache),
            "seed": self.seed,
            "tick": self.tick,
            "finished": self.finished,
            "outcome": self.outcome,
            "hostile_cooldown": self.hostile_cooldown,
            "proj_seq": self.proj_seq,
            "salvo_seq": self.salvo_seq,
            "cm_seq": self.cm_seq,
            "npc_hit_seq": self.npc_hit_seq,
            "comms_delay": self.comms_delay,
            "comms_scale_mps": self.comms_scale_mps,
            "comms_seq": self.comms_seq,
            "pending_comms": [dict(pkt, payload=dict(pkt["payload"])) for pkt in self.pending_comms],
            "contacts": [
                {
                    "id": c["id"],
                    "kind": c.get("kind", "beacon"),
                    "position_m": list(c["position_m"]),
                    "velocity_mps": list(c["velocity_mps"]),
                    "mass_kg": float(c.get("mass_kg", 900.0)),
                    "emission": float(c.get("emission", 1.0)),
                    "base_emission": float(c.get("base_emission", c.get("emission", 1.0))),
                    "gravity_bound": bool(c.get("gravity_bound", False)),
                    "hostile": bool(c.get("hostile", False)),
                    **({"iff_mode": c["iff_mode"]} if "iff_mode" in c else {}),
                    **({"iff_code": c["iff_code"]} if "iff_code" in c else {}),
                    **({"hull_id": c["hull_id"]} if "hull_id" in c else {}),
                    **({"anonymous_until_tracked": bool(c["anonymous_until_tracked"])} if c.get("anonymous_until_tracked") else {}),
                    **({"thermal_burst": dict(c["thermal_burst"])} if isinstance(c.get("thermal_burst"), dict) else {}),
                    **({"forward_world": list(c["forward_world"])} if c.get("forward_world") is not None else {}),
                    **({"up_world": list(c["up_world"])} if c.get("up_world") is not None else {}),
                    **({"ai_profile": c.get("ai_profile")} if "ai_profile" in c else {}),
                    **({"cm_ammo": c["cm_ammo"], "pd_ammo": c["pd_ammo"],
                        "ai_cm_cooldown": c["ai_cm_cooldown"], "ai_pd_cooldown": c["ai_pd_cooldown"]}
                       if "cm_ammo" in c or "pd_ammo" in c or c.get("ai_profile") else {}),
                    **({"subsystems": {sk: {"health": sn.health, "status": sn.status} for sk, sn in c["subsystems"].nodes.items()}} if "subsystems" in c else {}),
                }
                for c in self.contacts
            ],
        }
        if len(self.ships) > 1 or allow_cont:
            ckpt["ships"] = {sid: s.export_state(continuous=allow_cont) for sid, s in self.ships.items()}
            ckpt["projectiles"] = [dict(p) for p in self.projectiles]
            ckpt["outbound_salvos"] = [dict(s) for s in self.outbound_salvos]
            ckpt["countermeasures"] = [dict(cm) for cm in self.countermeasures]
            ckpt["active_transfers"] = [dict(x) for x in self.active_transfers]
            ckpt["transfer_seq"] = self.transfer_seq
            ckpt["fleet_c2"] = self.fleet_c2.export_state()
        ckpt["narrative"] = self.narrative.export_state()
        ckpt["transfer_completed_count"] = self.transfer_completed_count
        if self.probes or self.probe_seq:
            ckpt["probes"] = export_probes(self.probes)
            ckpt["probe_seq"] = int(self.probe_seq)
        ckpt["difficulty"] = self.difficulty
        if self._stranded_ticks > 0:
            ckpt["stranded_ticks"] = int(self._stranded_ticks)
        if self.sandbox is not None:
            ckpt["sandbox"] = self.sandbox.export_state()
        if self.shakedown is not None:
            ckpt["shakedown"] = self.shakedown.export_state()
        if self.operation is not None:
            ckpt["operation"] = self.operation.export_state()
            ckpt["debrief"] = self.debrief
        return ckpt

    @classmethod
    def from_checkpoint(cls, data_or_path, *, solo_mode=True, join_token=None, epoch=None, resume_armed=False):
        data = json.loads(Path(data_or_path).read_text(encoding="utf-8")) if isinstance(data_or_path, (str, Path)) else data_or_path
        sim = cls(
            scenario_id=data["scenario_id"],
            seed=int(data.get("seed", 0)),
            epoch=epoch,
            solo_mode=solo_mode,
            join_token=join_token,
            # Continuous saves also contain a ships table. The top-level
            # primary hull override must be applied before restoring stores.
            hull_id=data.get("hull_id"),
            loadout_id=data.get("loadout_id"),
            comms_delay=bool(data.get("comms_delay", False)),
            comms_scale_mps=float(data.get("comms_scale_mps", 15000.0)),
            difficulty=data.get("difficulty", "spacer"),
        )
        sim.tick = int(data.get("tick", 0))
        sim.theater_enabled = bool(data.get("theater_enabled", sim.theater_enabled))
        saved_sector = data.get("sector_id")
        if sim.theater_enabled and saved_sector and saved_sector in THEATER_SECTORS and saved_sector != sim.sector_id:
            sec_data = get_theater_sector(saved_sector)
            sim.sector_id = sec_data["sector_id"]
            sim.sector_title = sec_data["title"]
            sim.gravity_sources = [GravitySource.from_dict(g) for g in sec_data.get("gravity_sources", ())]
            sim.contacts = [sim._build_contact(c, idx) for idx, c in enumerate(sec_data["contacts"])]
            for s in sim.ships.values():
                s.sector.reset_for_sector(sim.contacts, s.docking)
        sim.sector_jumps = int(data.get("sector_jumps", 0))
        if isinstance(data.get("theater_cache"), dict):
            sim.theater_cache = dict(data["theater_cache"])
        sim._sync_ephemeris(sim.tick * DT)
        sim.finished = bool(data.get("finished", False))
        sim.outcome = str(data.get("outcome", "IN_PROGRESS"))
        sim._stranded_ticks = int(data.get("stranded_ticks", 0))
        sim.hostile_cooldown = int(data.get("hostile_cooldown", sim.hostile_cooldown))
        sim.proj_seq = int(data.get("proj_seq", 0))
        sim.salvo_seq = int(data.get("salvo_seq", 0))
        sim.cm_seq = int(data.get("cm_seq", 0))
        sim.npc_hit_seq = int(data.get("npc_hit_seq", 0))
        sim.comms_seq = int(data.get("comms_seq", 0))
        if isinstance(data.get("pending_comms"), list):
            sim.pending_comms = [dict(pkt, payload=dict(pkt.get("payload", {}))) for pkt in data["pending_comms"]]
        saved_contacts = data.get("contacts", ())
        if isinstance(saved_contacts, list) and saved_contacts:
            saved_ids = {saved_c["id"] for saved_c in saved_contacts if isinstance(saved_c, dict) and "id" in saved_c}
            sim.contacts = [c for c in sim.contacts if c["id"] in saved_ids]
        for saved_c in saved_contacts:
            live_c = sim._find_contact(saved_c["id"])
            if live_c is None:
                sim.contacts.append(sim._build_contact(saved_c, len(sim.contacts)))
                continue
            if live_c:
                live_c["position_m"] = list(saved_c["position_m"])
                live_c["velocity_mps"] = list(saved_c["velocity_mps"])
                live_c["hostile"] = bool(saved_c.get("hostile", False))
                if "mass_kg" in saved_c:
                    live_c["mass_kg"] = float(saved_c["mass_kg"])
                if "emission" in saved_c:
                    live_c["emission"] = float(saved_c["emission"])
                if "base_emission" in saved_c:
                    live_c["base_emission"] = float(saved_c["base_emission"])
                for ek in ("iff_mode", "iff_code", "hull_id"):
                    if ek in saved_c:
                        live_c[ek] = saved_c[ek]
                if "anonymous_until_tracked" in saved_c:
                    live_c["anonymous_until_tracked"] = bool(saved_c["anonymous_until_tracked"])
                if isinstance(saved_c.get("thermal_burst"), dict):
                    live_c["thermal_burst"] = dict(saved_c["thermal_burst"])
                for ck in ("forward_world", "up_world"):
                    if ck in saved_c:
                        live_c[ck] = list(saved_c[ck])
                if "ai_profile" in saved_c:
                    live_c["ai_profile"] = saved_c["ai_profile"]
                for ai_k in ("cm_ammo", "pd_ammo", "ai_cm_cooldown", "ai_pd_cooldown"):
                    if ai_k in saved_c:
                        live_c[ai_k] = int(saved_c[ai_k])
                if "subsystems" in saved_c:
                    live_c["subsystems"] = SubsystemSet(seed=sim.seed, initial=saved_c["subsystems"])
        if "projectiles" in data:
            sim.projectiles = [dict(p) for p in data["projectiles"]]
        if "outbound_salvos" in data:
            sim.outbound_salvos = [dict(s) for s in data["outbound_salvos"]]
        if "countermeasures" in data:
            sim.countermeasures = [dict(cm) for cm in data["countermeasures"]]
        if "probes" in data:
            sim.probes = restore_probes(data["probes"])
            sim.probe_seq = int(data.get("probe_seq", len(sim.probes)))
        if "active_transfers" in data:
            sim.active_transfers = [dict(x) for x in data["active_transfers"]]
            sim.transfer_seq = int(data.get("transfer_seq", 0))
        if isinstance(data.get("fleet_c2"), dict):
            sim.fleet_c2.restore_state(data["fleet_c2"])
        if isinstance(data.get("narrative"), dict):
            sim.narrative.restore_state(data["narrative"])
        sim.transfer_completed_count = int(data.get("transfer_completed_count", 0))
        if sim.sandbox is not None and isinstance(data.get("sandbox"), dict):
            sim.sandbox.restore_state(data["sandbox"])
        if sim.shakedown is not None and isinstance(data.get("shakedown"), dict):
            sim.shakedown.restore_state(data["shakedown"])
        if data.get("ships"):
            for sid, sdata in data["ships"].items():
                if sid in sim.ships:
                    sim.ships[sid].restore_state(sdata, sim.contacts, resume_armed=resume_armed)
        else:
            sim.primary_ship.restore_state(data, sim.contacts, resume_armed=resume_armed)
        sim._refresh_all_tracks()
        if sim.operation is not None:
            sim.operation.restore(data["operation"], sim.tick)
            if hasattr(sim.operation, "restore_world"):
                sim.operation.restore_world(sim)
            sim.debrief = data.get("debrief")
        # Keep the input so replay can perform restore-time transitions itself.
        sim._trace_checkpoint_origin = (deepcopy(data), bool(resume_armed))
        return sim

    def _check_stranded_fuel_loss(self, obj, p_ship):
        """Fail cleanly as STRANDED_OUT_OF_FUEL if both main and RCS tanks are empty and unable to coast into target/abort."""
        if not (self.manifest.get("stranded_loss_enabled", False) or obj.get("stranded_loss_enabled", False)):
            return
        if getattr(p_ship.systems, "unlimited_rcs", False) or p_ship.docking.latched:
            self._stranded_ticks = 0
            return
        if p_ship.systems.main_fuel_kg > 0.01 or p_ship.systems.rcs_fuel_kg > 0.01:
            self._stranded_ticks = 0
            return
        check_targets = []
        if obj.get("target_id"):
            check_targets.append((obj["target_id"], float(obj.get("radius_m", 25.0))))
        if obj.get("berth_id"):
            check_targets.append((obj["berth_id"], 25.0))
        if obj.get("abort_id"):
            check_targets.append((obj["abort_id"], float(obj.get("abort_radius_m", 30.0))))
        coasting_in = False
        for tid, rad in check_targets:
            c = self._find_contact(tid)
            if c is None:
                continue
            dist_m, _spd, closing_mps = p_ship.motion.relative(tuple(c["position_m"]), tuple(c.get("velocity_mps", ZERO)))
            if dist_m <= rad or closing_mps > 0.25:
                coasting_in = True
                break
        if coasting_in:
            self._stranded_ticks = 0
            return
        self._stranded_ticks += 1
        if self._stranded_ticks >= 600:
            self.finished = True
            self.outcome = "STRANDED_OUT_OF_FUEL"

    def mission_brief(self):
        return deepcopy(self._mission_brief)

    def mission_status_for(self, ship_id=None):
        from .mission_brief import build_mission_status

        ship = self.ships.get(ship_id, self.primary_ship) if ship_id else self.primary_ship
        primary_id = self.primary_target_id(ship)
        c = self.find_entity(primary_id, exclude_ship=ship.ship_id)
        t_pos = tuple(c["position_m"]) if c else ZERO
        t_vel = tuple(c.get("velocity_mps", ZERO)) if c else ZERO
        distance, _speed, closing = ship.motion.relative(t_pos, t_vel)
        return build_mission_status(
            self,
            ship,
            self._mission_brief,
            distance_m=distance,
            closing_mps=closing,
            threats=ship._incoming_threats(),
        )

    def snapshot_for(self, ship_id):
        ship = self.ships.get(ship_id, self.primary_ship)
        return ship.snapshot_dict(self)

    def snapshot(self):
        """Return primary snapshot plus authoritative 'fleet' ground truth in server traces only (stripped from TCP views)."""
        snap = self.snapshot_for(self.primary_ship_id)
        if len(self.ships) > 1:
            snap["fleet"] = {sid: self.snapshot_for(sid) for sid in self.ships}
        return snap
