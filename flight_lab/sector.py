"""Belt Sector state: multi-station dock services, contracts, safe cruise skip & checkpoints."""
import json
from pathlib import Path

from .docking import Berth
from .motion import ZERO, clamp, dist, norm, sub

VALID_SERVICES = frozenset({"refuel", "coolant", "repair", "rearm"})
VALID_CRUISE_RATES = frozenset({1, 4, 8})
SERVICE_DURATION_TICKS = {
    "refuel": 120,   # 2 s timed refuel cycle
    "coolant": 90,   # 1.5 s purge/flush
    "repair": 150,   # 2.5 s hull/system bench repair
    "rearm": 90,     # 1.5 s magazine/capacitor load
}

DEFAULT_CONTRACTS = (
    {
        "id": "haul_salvage",
        "kind": "haul_salvage",
        "title": "Tow dead_rock_salvage to ceres_relay",
        "target_id": "dead_rock_salvage",
        "dest_berth": "ceres_relay",
        "deadline_s": 3600.0,
    },
    {
        "id": "contested_delivery",
        "kind": "contested_delivery",
        "title": "Dock emergency spare at ceres_relay",
        "dest_berth": "ceres_relay",
        "deadline_s": 3600.0,
    },
    {
        "id": "distress_escort",
        "kind": "distress_escort",
        "title": "Neutralize raider_patrol or dock pallas_refinery",
        "hostile_id": "raider_patrol",
        "dest_berth": "pallas_refinery",
        "deadline_s": 3600.0,
    },
)


class SectorController:
    """Authoritative Belt Sector manager (contracts, timed berth services, safe cruise compression)."""

    def __init__(self, manifest):
        self.enabled = manifest.get("objective", {}).get("type") == "sector_sandbox"
        default_contracts = DEFAULT_CONTRACTS if (self.enabled and not manifest.get("living_sandbox")) else ()
        self.contracts = {c["id"]: dict(c, status="AVAILABLE", accepted_tick=None) for c in manifest.get("contracts", default_contracts)}
        self.active_contract_id = None
        self.completed_contracts = []
        self.credits = 0
        self.last_salvage_receipt = None
        self.last_salvage_rejection = None
        self._last_rejected_berth = None
        self.active_service = None
        self.cruise_rate = 1
        self.cruise_reason = "manual_1x"
        self.berth_ids = [
            c["id"] for c in manifest.get("contacts", ()) if c.get("kind") == "berth"
        ]

    def can_cruise_skip(self, systems, assist, docking, salvos, tracks, has_input):
        if docking.latched:
            return False, "docked_latched"
        if not systems.sas_enabled:
            return False, "sas_off"
        if has_input:
            return False, "manual_input"
        if systems.thermal_trip or systems.drive_temp_k >= systems.t_warn_k:
            return False, "thermal_hot"
        if assist.phase in ("FLIP", "BRAKE"):
            return False, f"assist_{assist.phase.lower()}"
        if any(s.get("active", True) for s in salvos):
            return False, "incoming_salvo"
        for tr in tracks.values():
            if tr.get("hostile") and not tr.get("lost") and (tr.get("range_m") or 99999.0) <= 4500.0:
                return False, "hostile_proximity"
        return True, "safe"

    def set_cruise_rate(self, rate, systems, assist, docking, salvos, tracks, has_input):
        try:
            r = int(rate)
        except (TypeError, ValueError):
            raise ValueError(f"invalid_cruise_rate:{rate}")
        if r not in VALID_CRUISE_RATES:
            raise ValueError(f"invalid_cruise_rate:{rate}")
        if r == 1:
            self.cruise_rate = 1
            self.cruise_reason = "player_1x"
            return 1
        ok, reason = self.can_cruise_skip(systems, assist, docking, salvos, tracks, has_input)
        if not ok:
            self.cruise_rate = 1
            self.cruise_reason = reason
            return 1, reason
        self.cruise_rate = r
        self.cruise_reason = f"cruise_{r}x"
        return r, None

    def maybe_drop_cruise(self, systems, assist, docking, salvos, tracks, has_input, new_alerts=False):
        if self.cruise_rate <= 1:
            return None
        if new_alerts:
            self.cruise_rate = 1
            self.cruise_reason = "alert"
            return "alert"
        ok, reason = self.can_cruise_skip(systems, assist, docking, salvos, tracks, has_input)
        if not ok:
            self.cruise_rate = 1
            self.cruise_reason = reason
            return reason
        return None

    def reset_for_sector(self, contacts, docking):
        """Update berth roster after a theater sector transition while preserving contracts & credits."""
        self.berth_ids = [c["id"] for c in contacts if c.get("kind") == "berth"]
        self.active_service = None
        self.cruise_rate = 1
        self.cruise_reason = "sector_transit"
        docking.state = "FREE"
        docking.capture_ticks = 0
        docking.latched_offset_m = None
        if self.berth_ids:
            self.select_berth(self.berth_ids[0], contacts, docking)
        else:
            docking.berth = None

    def select_berth(self, berth_id, contacts, docking):
        if berth_id not in self.berth_ids:
            raise ValueError(f"unknown_berth:{berth_id}")
        for c in contacts:
            if c["id"] == berth_id:
                docking.berth = Berth(
                    id=c["id"],
                    position_m=tuple(float(x) for x in c["position_m"]),
                    velocity_mps=tuple(float(x) for x in c.get("velocity_mps", ZERO)),
                    forward_world=tuple(float(x) for x in c.get("forward_world", (-1.0, 0.0, 0.0))),
                    up_world=tuple(float(x) for x in c.get("up_world", (0.0, 0.0, 1.0))),
                )
                return c["id"]
        raise ValueError(f"unknown_berth:{berth_id}")

    def accept_contract(self, contract_id, tick):
        c = self.contracts.get(contract_id)
        if c is None:
            raise ValueError(f"unknown_contract:{contract_id}")
        if c["status"] == "COMPLETED" or contract_id in self.completed_contracts:
            raise ValueError(f"contract_already_completed:{contract_id}")
        c["status"] = "ACTIVE"
        c["accepted_tick"] = int(tick)
        self.active_contract_id = contract_id
        self._last_rejected_berth = None
        self.last_salvage_rejection = None
        return dict(c)

    def start_service(self, kind, docking):
        act = str(kind).lower()
        if act not in VALID_SERVICES:
            raise ValueError(f"unknown_service:{kind}")
        if not docking.latched or docking.berth is None:
            raise ValueError("not_docked")
        ticks = SERVICE_DURATION_TICKS[act]
        self.active_service = {"kind": act, "berth_id": docking.berth.id, "ticks_left": ticks, "total_ticks": ticks}
        return dict(self.active_service)

    def step_service(self, dt, docking, systems, subsystems, sensors, compartments=None):
        """Advance docked timed repair/refuel/coolant/rearm. Returns completed service name or None."""
        if self.active_service is None:
            return None
        if not docking.latched:
            self.active_service = None
            return None
        svc = self.active_service
        kind = svc["kind"]
        if kind == "refuel":
            systems.main_fuel_kg = min(systems.main_fuel_cap_kg, systems.main_fuel_kg + 120.0 * dt)
            systems.rcs_fuel_kg = min(systems.rcs_fuel_cap_kg, systems.rcs_fuel_kg + 35.0 * dt)
        elif kind == "coolant":
            systems.drive_temp_k = max(systems.ambient_k, systems.drive_temp_k - 180.0 * dt)
            systems.heatsink_temp_k = max(295.0, systems.heatsink_temp_k - 150.0 * dt)
            systems.radiator_deployed = True
            if systems.drive_temp_k <= systems.t_reset_k and systems.heatsink_temp_k <= systems.heatsink_reset_k:
                systems.thermal_trip = False
                for b in systems.banks.values():
                    if b.status == "TRIPPED":
                        b.status = "NOMINAL"
        elif kind == "repair":
            for node in subsystems.nodes.values():
                node.health = clamp(node.health + 0.50 * dt, 0.0, 1.0)
                node.stress = clamp(node.stress - 0.50 * dt, 0.0, 1.0)
                node.status = "NOMINAL" if node.health >= 0.70 else "DEGRADED"
            sensors.health = clamp(sensors.health + 0.50 * dt, 0.0, 1.0)
            systems.radiator_health = clamp(systems.radiator_health + 0.50 * dt, 0.0, 1.0)
            systems.reactor_health = clamp(systems.reactor_health + 0.50 * dt, 0.0, 1.0)
            systems.rcs_health = clamp(systems.rcs_health + 0.50 * dt, 0.0, 1.0)
            systems.optics_health = clamp(systems.optics_health + 0.50 * dt, 0.0, 1.0)
            systems.hud_bus_online = True
            systems.sensors_online = True
            systems.optics_online = True
            for b in systems.banks.values():
                b.status = "NOMINAL"
            systems.juice_doses = systems.juice_doses_cap
            systems.juice_active_ticks = 0
            systems.stim_load = 0.0
            systems.stim_cooldown_ticks = 0
            systems.crew_stress = 0.0
            systems.g_loc_active = False
            systems.spare_parts = systems.spare_parts_cap
            if compartments is not None:
                for comp in compartments.compartments.values():
                    comp.fire_level = max(0.0, comp.fire_level - 0.50 * dt)
                    comp.breach_rate = max(0.0, comp.breach_rate - 0.50 * dt)
                    comp.coolant_leak = max(0.0, comp.coolant_leak - 0.50 * dt)
                    comp.temp_k = 295.0
                if svc["ticks_left"] <= 1:
                    compartments.repair_all()
        elif kind == "rearm":
            systems.pd_ammo = systems.pd_ammo_cap
            systems.railgun_ammo = systems.railgun_ammo_cap
            systems.torpedo_ammo = systems.torpedo_ammo_cap
            systems.ordnance_ammo = systems.ordnance_ammo_cap
            systems.cm_ammo = systems.cm_ammo_cap
            systems.pd_capacitor_mj = systems.pd_capacitor_max_mj

        svc["ticks_left"] -= 1
        if svc["ticks_left"] <= 0:
            self.active_service = None
            return kind
        return None

    def evaluate_contracts(self, tick, dt, docking, tether, contacts, motion, transfer_count=0, *, ship_id="ship"):
        if not self.active_contract_id:
            return None
        c = self.contracts.get(self.active_contract_id)
        if not c or c["status"] != "ACTIVE":
            return None
        ckind = c["kind"]
        done = False
        if ckind in ("contested_delivery", "stealth_blockade"):
            done = docking.latched and docking.berth is not None and docking.berth.id == c["dest_berth"]
        elif ckind == "convoy_resupply":
            done = (
                (docking.latched and docking.berth is not None and docking.berth.id == c["dest_berth"])
                or int(transfer_count) > int(c.get("baseline_transfers", 0))
            )
        elif ckind in ("haul_salvage", "gravity_salvage"):
            dest = next((ct for ct in contacts if ct["id"] == c["dest_berth"]), None)
            wreck = next((ct for ct in contacts if ct["id"] == c["target_id"]), None)
            if wreck is not None:
                near_wrong_id = None
                for bc in contacts:
                    if bc.get("kind") != "berth" or bc["id"] == c["dest_berth"]:
                        continue
                    b_dist = dist(tuple(wreck["position_m"]), tuple(bc["position_m"]))
                    b_spd = norm(sub(tuple(wreck.get("velocity_mps", ZERO)), tuple(bc.get("velocity_mps", ZERO))))
                    docked_wrong = (
                        docking.latched and docking.berth is not None and docking.berth.id == bc["id"]
                        and tether.state == "ATTACHED" and tether.target_id == c["target_id"]
                    )
                    if (b_dist <= 120.0 and b_spd <= 1.5) or docked_wrong:
                        near_wrong_id = bc["id"]
                        rej_info = {
                            "reject_reason": "wrong_receiving_berth",
                            "berth_id": bc["id"],
                            "expected_berth": c["dest_berth"],
                            "target_id": c["target_id"],
                            "custodian": ship_id,
                        }
                        self.last_salvage_rejection = dict(rej_info)
                        if self._last_rejected_berth != bc["id"]:
                            self._last_rejected_berth = bc["id"]
                            return (
                                "salvage_transfer_rejected",
                                c["id"],
                                rej_info,
                            )
                        break
                    if self._last_rejected_berth == bc["id"] and b_dist <= 180.0:
                        near_wrong_id = bc["id"]
                if near_wrong_id is None:
                    self._last_rejected_berth = None
                    self.last_salvage_rejection = None

            if dest and wreck:
                d_berth = dist(tuple(wreck["position_m"]), tuple(dest["position_m"]))
                v_rel = norm(sub(tuple(wreck.get("velocity_mps", ZERO)), tuple(dest.get("velocity_mps", ZERO))))
                docked_booked = (
                    d_berth <= 250.0 and docking.latched and docking.berth is not None
                    and docking.berth.id == c["dest_berth"]
                    and tether.state == "ATTACHED" and tether.target_id == c["target_id"]
                )
                if (d_berth <= 120.0 and v_rel <= 1.5) or docked_booked:
                    peak_n = round(float(getattr(tether, "peak_tension_n", tether.last_tension_n)), 1)
                    if tether.state == "ATTACHED" and tether.target_id == c["target_id"]:
                        tether.detach()
                    wreck["velocity_mps"] = list(dest.get("velocity_mps", [0.0, 0.0, 0.0]))
                    wreck["custodian"] = c["dest_berth"]
                    wreck["delivered"] = True
                    reward = int(c.get("reward_credits", 500))
                    self.last_salvage_receipt = {
                        "id": f"RCV-{c['id']}",
                        "contract_id": c["id"],
                        "target_id": c["target_id"],
                        "cargo_label": str(c.get("cargo_label") or c["target_id"]),
                        "berth_id": c["dest_berth"],
                        "custodian": c["dest_berth"],
                        "customer": str(c.get("customer") or c["dest_berth"]),
                        "reward_credits": reward,
                        "peak_load_n": peak_n,
                        "tick": int(tick),
                        "credited": True,
                    }
                    self.last_salvage_rejection = None
                    done = True
        elif ckind == "bounty_duel":
            hostile = next((ct for ct in contacts if ct["id"] == c.get("hostile_id")), None)
            subs = hostile.get("subsystems") if hostile else None
            done = bool(subs and subs.mission_kill())
        elif ckind in ("distress_escort", "distress_rescue"):
            hostile = next((ct for ct in contacts if ct["id"] == c.get("hostile_id")), None)
            subs = hostile.get("subsystems") if hostile else None
            if (subs and subs.mission_kill()) or (docking.latched and docking.berth and docking.berth.id == c["dest_berth"]):
                done = True
        if done:
            c["status"] = "COMPLETED"
            if c["id"] not in self.completed_contracts:
                self.completed_contracts.append(c["id"])
                self.credits += int(c.get("reward_credits", 500))
            cid = c["id"]
            self.active_contract_id = None
            self._last_rejected_berth = None
            self.last_salvage_rejection = None
            return ("contract_completed", cid)
        if (tick - (c["accepted_tick"] or 0)) * dt > float(c.get("deadline_s", 3600.0)):
            c["status"] = "FAILED"
            cid = c["id"]
            self.active_contract_id = None
            self._last_rejected_berth = None
            self.last_salvage_rejection = None
            return ("contract_failed", cid)
        return None

    def snapshot_dict(self):
        out = {
            "cruise_rate": self.cruise_rate,
            "cruise_reason": self.cruise_reason,
            "active_service": dict(self.active_service) if self.active_service else None,
            "active_contract_id": self.active_contract_id,
            "completed_contracts": list(self.completed_contracts),
            "credits": int(self.credits),
            "contracts": {k: dict(v) for k, v in self.contracts.items()},
        }
        if self.last_salvage_receipt is not None:
            out["salvage_receipt"] = dict(self.last_salvage_receipt)
        if self.last_salvage_rejection is not None:
            out["salvage_rejection"] = dict(self.last_salvage_rejection)
        return out
