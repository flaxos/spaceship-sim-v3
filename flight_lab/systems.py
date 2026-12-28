"""Coupled ship propulsion banks, propellant mass, power bus, and thermal loop."""
from dataclasses import dataclass, field
import math

from .motion import clamp


VALID_BANK_STATES = frozenset({"NOMINAL", "DEGRADED", "TRIPPED", "ISOLATED"})
VALID_RADIATOR_MODES = frozenset({"BALANCED", "DRIVE_PRIORITY", "COOL_PURGE"})
VALID_BUS_KEYS = ("drive", "rcs", "coolant", "sensors", "pd")
VALID_BRIDGE_CLASSES = ("SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC")
VALID_CAM_WALL_MODES = ("FWD_OPTICAL", "AFT_RETRO", "DOCK_CAM", "SYNTHETIC_WIRE")
CAM_WALL_ALIASES = {
    "FWD": "FWD_OPTICAL",
    "FORWARD": "FWD_OPTICAL",
    "OPTICAL": "FWD_OPTICAL",
    "FWD_OPTICAL": "FWD_OPTICAL",
    "AFT": "AFT_RETRO",
    "RETRO": "AFT_RETRO",
    "AFT_RETRO": "AFT_RETRO",
    "DOCK": "DOCK_CAM",
    "DOCK_CAM": "DOCK_CAM",
    "SYNTH": "SYNTHETIC_WIRE",
    "WIRE": "SYNTHETIC_WIRE",
    "SYNTHETIC": "SYNTHETIC_WIRE",
    "SYNTHETIC_WIRE": "SYNTHETIC_WIRE",
}
HULL_BRIDGE_CLASS = {
    "kestrel_recon": "SMALL_CANOPY",
    "horizon_scout": "SMALL_CANOPY",
    "zephyr_racer": "SMALL_CANOPY",
    "corvette_escort": "MEDIUM_DECK",
    "morrigan_patrol": "MEDIUM_DECK",
    "lab_courier": "MEDIUM_DECK",
    "lab_ship": "MEDIUM_DECK",
    "umbra_stealth": "MEDIUM_DECK",
    "sol_clipper": "MEDIUM_DECK",
    "helios_yacht": "MEDIUM_DECK",
    "bastion_gunship": "LARGE_CIC",
    "heavy_tug": "LARGE_CIC",
    "canton_ice_hauler": "LARGE_CIC",
    "kepler_research": "LARGE_CIC",
    "belter_ferry": "LARGE_CIC",
    "halberd_destroyer": "LARGE_CIC",
    "aegis_cruiser": "LARGE_CIC",
}


def bridge_class_for_hull(hull_id: str, role_class: str = "") -> str:
    """Resolve canonical cockpit/bridge architecture class for a spacecraft hull."""
    hid = str(hull_id or "").lower()
    if hid in HULL_BRIDGE_CLASS:
        return HULL_BRIDGE_CLASS[hid]
    role = str(role_class or "").lower()
    if role in ("recon", "scout", "racing"):
        return "SMALL_CANOPY"
    if role in ("gunship", "tug", "mining", "research", "transport_third", "destroyer", "cruiser"):
        return "LARGE_CIC"
    return "MEDIUM_DECK"


@dataclass
class DriveBank:
    name: str
    status: str = "NOMINAL"
    rated_fraction: float = 0.5
    heat_multiplier: float = 1.0

    def active(self):
        return self.status in ("NOMINAL", "DEGRADED")

    def to_dict(self):
        return {
            "name": self.name,
            "status": self.status,
            "rated_fraction": self.rated_fraction,
            "heat_multiplier": self.heat_multiplier,
        }


@dataclass
class ShipSystems:
    ceiling: float = 1.0
    dry_mass_kg: float = 850.0
    main_fuel_kg: float = 120.0
    rcs_fuel_kg: float = 30.0
    main_max_n: float = 1000.0
    rcs_max_n: float = 100.0
    main_ve: float = 1000.0
    rcs_ve: float = 200.0
    physics_model: str = "kinematic"
    rcs_torque_nm: float = 240.0
    rcs_moment_arm_m: float = 2.4
    max_safe_g: float = 1.5
    sas_enabled: bool = True
    unlimited_rcs: bool = False
    crew_stress: float = 0.0
    g_loc_active: bool = False
    last_accel_g: float = 0.0
    active_patch: dict | None = None
    juice_doses: int = 3
    juice_doses_cap: int = 3
    juice_active_ticks: int = 0
    stim_load: float = 0.0
    stim_cooldown_ticks: int = 0
    reactor_max_mw: float = 10.0
    reactor_cap: float = 1.0
    reactor_health: float = 1.0
    avionics_mw: float = 0.5
    drive_full_mw: float = 6.0
    rcs_full_mw: float = 1.0
    coolant_full_mw: float = 1.5
    bus_split: dict = field(default_factory=lambda: {
        "drive": 0.68,
        "rcs": 0.14,
        "coolant": 0.14,
        "sensors": 0.04,
        "pd": 0.0,
    })
    radiator_mode: str = "BALANCED"
    radiator_deployed: bool = True
    radiator_health: float = 1.0
    heatsink_temp_k: float = 295.0
    heatsink_max_k: float = 480.0
    heatsink_reset_k: float = 360.0
    drive_temp_k: float = 300.0
    last_temp_rate_ks: float = 0.0
    ambient_k: float = 290.0
    t_warn_k: float = 650.0
    t_trip_k: float = 850.0
    t_reset_k: float = 550.0
    thermal_trip: bool = False
    overdrive: bool = False
    hud_bus_online: bool = True
    sensors_online: bool = True
    optics_online: bool = True
    optics_health: float = 1.0
    bridge_shutter_closed: bool = False
    cam_wall_mode: str = "FWD_OPTICAL"
    rcs_health: float = 1.0
    jammer_enabled: bool = False
    jammer_mw: float = 1.2
    pd_capacitor_mj: float = 12.0
    pd_capacitor_max_mj: float = 12.0
    pd_ammo: int = 24
    cm_ammo: int = 8
    probe_ammo: int = 4
    weapon_mount: str = "FIXED_FORWARD"
    weapon_gimbal_deg: float = 0.0
    railgun_ammo: int = 12
    railgun_recoil_ns: float = 180.0
    railgun_damage: float = 0.65
    railgun_muzzle_mps: float = 6000.0
    railgun_cooldown_ticks: int = 0
    railgun_cap_draw_mj: float = 2.5
    railgun_waste_heat_mj: float = 0.0
    torpedo_ammo: int = 4
    ordnance_family: str = ""
    ordnance_variant: str = ""
    ordnance_ammo: int = 0
    ordnance_ammo_cap: int = 0
    hull_id: str = "lab_ship"
    role_class: str = "courier"
    visual_model: str = ""
    bridge_class_override: str = ""
    loadout_id: str = "standard"
    cabin_class: str = "SECOND_CLASS"
    signature_multiplier: float = 1.0
    sensor_range_multiplier: float = 1.0
    mining_yield_multiplier: float = 1.0
    cargo_cap_kg: float = 200.0
    cargo_kg: float = 0.0
    main_fuel_cap_kg: float = 120.0
    rcs_fuel_cap_kg: float = 30.0
    radiator_area_m2: float = 18.0
    pd_ammo_cap: int = 24
    cm_ammo_cap: int = 8
    probe_ammo_cap: int = 4
    railgun_ammo_cap: int = 12
    torpedo_ammo_cap: int = 4
    spare_parts: int = 4
    spare_parts_cap: int = 8
    hardpoints: dict = field(default_factory=lambda: {
        "pd_turrets": 1, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 8, "tether_winch": 1,
    })
    banks: dict = field(default_factory=lambda: {
        "a": DriveBank("a", "NOMINAL", 0.5, 1.0),
        "b": DriveBank("b", "NOMINAL", 0.5, 1.0),
    })

    def __post_init__(self):
        self.reactor_cap = clamp(float(self.reactor_cap), 0.0, 1.0)
        self.ceiling = clamp(float(self.ceiling), 0.0, 1.0)
        self.main_fuel_cap_kg = max(float(self.main_fuel_cap_kg), float(self.main_fuel_kg))
        self.rcs_fuel_cap_kg = max(float(self.rcs_fuel_cap_kg), float(self.rcs_fuel_kg))
        self.pd_ammo_cap = max(int(self.pd_ammo_cap), int(self.pd_ammo))
        self.cm_ammo_cap = max(int(self.cm_ammo_cap), int(self.cm_ammo))
        self.railgun_ammo_cap = max(int(self.railgun_ammo_cap), int(self.railgun_ammo))
        self.torpedo_ammo_cap = max(int(self.torpedo_ammo_cap), int(self.torpedo_ammo))
        self.ordnance_ammo_cap = max(int(self.ordnance_ammo_cap), int(self.ordnance_ammo))

    @property
    def mass_kg(self):
        return self.dry_mass_kg + max(0.0, self.cargo_kg) + max(0.0, self.main_fuel_kg) + max(0.0, self.rcs_fuel_kg)

    @property
    def remaining_dv_mps(self):
        dry_plus_rcs = self.dry_mass_kg + max(0.0, self.cargo_kg) + max(0.0, self.rcs_fuel_kg)
        if self.main_fuel_kg <= 0.0 or dry_plus_rcs <= 0.0:
            return 0.0
        return self.main_ve * math.log(self.mass_kg / dry_plus_rcs)

    @property
    def drive_s_equiv(self):
        return (self.main_fuel_kg * self.main_ve) / self.main_max_n

    @property
    def rcs_s_equiv(self):
        return (self.rcs_fuel_kg * self.rcs_ve) / self.rcs_max_n

    def jammer_active(self) -> bool:
        reactor_mw = self.reactor_max_mw * self.reactor_cap * self.reactor_health
        return bool(self.jammer_enabled and self.sensors_online and reactor_mw >= (self.avionics_mw + self.jammer_mw * 0.5))

    def bus_mw(self, key):
        jam_draw = self.jammer_mw if self.jammer_active() else 0.0
        usable_mw = self.reactor_max_mw * self.reactor_cap * self.reactor_health - self.avionics_mw - jam_draw
        if usable_mw <= 0.0:
            return 0.0
        bs = self.bus_split
        total_w = 0.0
        for k in VALID_BUS_KEYS:
            w = bs.get(k, 0.0)
            if w > 0.0:
                total_w += w
        if total_w <= 0.0:
            return 0.0
        kv = bs.get(key, 0.0)
        return usable_mw * (kv if kv > 0.0 else 0.0) / total_w

    def bank_capacity_fraction(self):
        cap = sum(b.rated_fraction for b in self.banks.values() if b.active())
        if self.overdrive and cap > 0.0:
            cap = min(1.0, cap * 1.25)
        return clamp(cap, 0.0, 1.0)

    def thermal_limit_fraction(self):
        if self.thermal_trip or self.drive_temp_k >= self.t_trip_k or self.heatsink_temp_k >= self.heatsink_max_k:
            return 0.0
        if self.drive_temp_k <= self.t_warn_k:
            return 1.0
        span = max(1.0, self.t_trip_k - self.t_warn_k)
        frac = 1.0 - 0.35 * ((self.drive_temp_k - self.t_warn_k) / span)
        return clamp(frac, 0.65, 1.0)

    def available_limits(self, dt):
        """Return (drive_avail, rcs_avail, reasons) without mutating reserves."""
        reasons = []
        bank_cap = self.bank_capacity_fraction()
        power_drive = clamp(self.bus_mw("drive") / self.drive_full_mw, 0.0, 1.0)
        power_rcs = clamp(self.bus_mw("rcs") / self.rcs_full_mw, 0.0, 1.0)
        thermal_cap = self.thermal_limit_fraction()
        fuel_drive = (self.main_fuel_kg * self.main_ve) / (self.main_max_n * dt)
        fuel_rcs = math.inf if self.unlimited_rcs else (self.rcs_fuel_kg * self.rcs_ve) / (self.rcs_max_n * dt)

        drive_avail = min(self.ceiling, bank_cap, power_drive, thermal_cap, fuel_drive)
        if self.g_loc_active:
            drive_avail = min(drive_avail, 0.25)
        rcs_avail = min(power_rcs, fuel_rcs, clamp(self.rcs_health, 0.0, 1.0))

        if self.g_loc_active:
            reasons.append("g_loc")
        if self.thermal_trip:
            reasons.append("heat_soak_trip" if self.heatsink_temp_k >= self.heatsink_max_k else "thermal_trip")
        elif thermal_cap < 1.0:
            reasons.append("thermal_derate")
        if bank_cap < 1.0:
            reasons.append("bank_limited")
        if power_drive < 1.0 or power_rcs < 1.0:
            reasons.append("power_limited")
        if self.ceiling < 1.0:
            reasons.append("cap")
        if fuel_drive <= 0.0:
            reasons.append("drive_exhausted")
        if not self.unlimited_rcs and fuel_rcs <= 0.0:
            reasons.append("rcs_exhausted")
        return drive_avail, rcs_avail, reasons

    def max_acceleration(self, dt):
        drive_avail, _, _ = self.available_limits(dt)
        return (self.main_max_n * drive_avail) / max(1.0, self.mass_kg)

    def step_after_forces(self, dt, delivered_drive, rcs_actual_norm, *, rcs_rot_norm=0.0, accel_g=0.0, g_stress_scale=1.0):
        """Debit propellants and integrate drive/heatsink thermal, G-stress, and PD capacitor."""
        drive_burn_kg = (self.main_max_n * delivered_drive * dt) / self.main_ve
        rot_force_eq = (self.rcs_torque_nm / max(0.1, self.rcs_moment_arm_m)) * max(0.0, rcs_rot_norm)
        rcs_burn_kg = ((self.rcs_max_n * rcs_actual_norm + rot_force_eq) * dt) / self.rcs_ve
        self.main_fuel_kg = max(0.0, self.main_fuel_kg - drive_burn_kg)
        if not self.unlimited_rcs:
            self.rcs_fuel_kg = max(0.0, self.rcs_fuel_kg - rcs_burn_kg)

        active_banks = [b for b in self.banks.values() if b.active()]
        heat_mult = (
            max((b.heat_multiplier for b in active_banks), default=1.0)
            * (1.45 if self.overdrive else 1.0)
        )
        heat_rate = 14.0 * (delivered_drive ** 2) * heat_mult
        cool_power = clamp(self.bus_mw("coolant") / self.coolant_full_mw, 0.25, 1.5)
        mode_mult = {"BALANCED": 1.0, "DRIVE_PRIORITY": 1.35, "COOL_PURGE": 1.9}[self.radiator_mode]
        excess = max(0.0, self.drive_temp_k - self.ambient_k)
        rad_scale = max(0.2, self.radiator_area_m2 / 18.0)
        full_cool = (0.35 + 0.008 * excess) * cool_power * mode_mult * rad_scale * max(0.1, self.radiator_health)
        prev_temp_k = self.drive_temp_k
        if self.radiator_deployed:
            self.drive_temp_k = max(self.ambient_k, self.drive_temp_k + (heat_rate - full_cool) * dt)
            self.heatsink_temp_k = max(295.0, self.heatsink_temp_k - (0.6 + 0.02 * (self.heatsink_temp_k - 295.0)) * mode_mult * dt)
        else:
            # Retracted radiators suppress external IR emission by dumping rejected heat into internal heatsink.
            leak_cool = full_cool * 0.05
            absorbed = (heat_rate * 0.75 + 1.8 * self.reactor_cap + max(0.0, full_cool - leak_cool) * 0.25)
            self.drive_temp_k = max(self.ambient_k, self.drive_temp_k + (heat_rate * 0.35 - leak_cool) * dt)
            self.heatsink_temp_k = self.heatsink_temp_k + absorbed * dt
        self.last_temp_rate_ks = (self.drive_temp_k - prev_temp_k) / max(1e-6, float(dt))

        if self.drive_temp_k >= self.t_trip_k or self.heatsink_temp_k >= self.heatsink_max_k:
            self.thermal_trip = True
            for bank in self.banks.values():
                if bank.status in ("NOMINAL", "DEGRADED"):
                    bank.status = "TRIPPED"

        if self.juice_active_ticks > 0:
            self.juice_active_ticks -= 1
        if self.stim_cooldown_ticks > 0:
            self.stim_cooldown_ticks -= 1
        decay_rate = 0.012 if self.juice_active_ticks > 0 else 0.030
        self.stim_load = clamp(self.stim_load - decay_rate * dt, 0.0, 1.0)

        self.last_accel_g = float(accel_g)
        eff_max_g = self.effective_max_safe_g()
        if accel_g > eff_max_g:
            self.crew_stress = clamp(self.crew_stress + 0.045 * float(g_stress_scale) * (accel_g - eff_max_g) * dt, 0.0, 1.0)
        else:
            self.crew_stress = clamp(self.crew_stress - 0.06 * dt, 0.0, 1.0)
        if self.crew_stress >= 0.99 or self.stim_load >= 0.99:
            self.g_loc_active = True
        elif self.crew_stress <= 0.65 and self.stim_load <= 0.65:
            self.g_loc_active = False

        # Recharge point-defense capacitor from allocated PD bus MW.
        pd_mw = self.bus_mw("pd")
        self.pd_capacitor_mj = clamp(self.pd_capacitor_mj + pd_mw * dt, 0.0, self.pd_capacitor_max_mj)

    def ir_signature_kw(self, delivered_drive=0.0):
        """Approximate thermal emission in kW for passive IR visibility (scaled by hull stealth coating)."""
        sig_m = max(0.15, min(3.0, float(getattr(self, "signature_multiplier", 1.0) or 1.0)))
        plume_kw = max(0.0, delivered_drive) * self.main_max_n * 0.015
        rad_excess = max(0.0, self.drive_temp_k - self.ambient_k)
        rad_kw = rad_excess * (0.28 if self.radiator_deployed else 0.012) * sig_m
        idle_kw = 0.8 * self.reactor_cap * (1.0 if self.radiator_deployed else 0.35) * sig_m
        jam_kw = 18.0 if self.jammer_active() else 0.0
        return round(plume_kw + rad_kw + idle_kw + jam_kw, 3)

    def set_radiator_deploy(self, deployed):
        self.radiator_deployed = bool(deployed)

    def set_reactor_cap(self, fraction):
        self.reactor_cap = clamp(float(fraction), 0.0, 1.0)

    def set_bus_split(self, splits):
        cleaned = {}
        for key in VALID_BUS_KEYS:
            value = float(splits.get(key, self.bus_split.get(key, 0.0)))
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"invalid bus split for {key}")
            cleaned[key] = value
        total = sum(cleaned.values())
        if total <= 0.0:
            raise ValueError("total bus split must be positive")
        self.bus_split = {k: v / total for k, v in cleaned.items()}

    def set_radiator_mode(self, mode):
        upper = str(mode).upper()
        if upper not in VALID_RADIATOR_MODES:
            raise ValueError(f"unknown radiator mode {mode}")
        self.radiator_mode = upper

    def set_bank_state(self, bank_id, action):
        bank = self.banks.get(str(bank_id).lower())
        if bank is None:
            raise ValueError(f"unknown drive bank {bank_id}")
        act = str(action).lower()
        if act == "isolate":
            bank.status = "ISOLATED"
        elif act in ("restore", "reset"):
            if self.drive_temp_k > self.t_reset_k or self.heatsink_temp_k > self.heatsink_reset_k:
                raise ValueError("drive_too_hot")
            self.thermal_trip = False
            bank.status = "DEGRADED" if bank.heat_multiplier > 1.05 else "NOMINAL"
        else:
            raise ValueError(f"unknown bank action {action}")

    def set_breaker(self, target, action):
        tgt = str(target).lower()
        act = str(action).lower()
        if act not in ("trip", "reset"):
            raise ValueError(f"unknown breaker action {action}")
        online = act == "reset"
        if tgt in ("hud", "hud_bus"):
            self.hud_bus_online = online
        elif tgt in ("sensors", "sensor_bus"):
            self.sensors_online = online
        elif tgt in ("optics", "optics_cam", "cameras"):
            if online and self.optics_health <= 0.0:
                raise ValueError("optics_destroyed")
            self.optics_online = online
        elif tgt in ("drive", "thermal"):
            if not online:
                self.thermal_trip = True
            else:
                if self.drive_temp_k > self.t_reset_k or self.heatsink_temp_k > self.heatsink_reset_k:
                    raise ValueError("drive_too_hot")
                self.thermal_trip = False
                for bank in self.banks.values():
                    if bank.status == "TRIPPED":
                        bank.status = "DEGRADED" if bank.heat_multiplier > 1.05 else "NOMINAL"
        else:
            raise ValueError(f"unknown breaker {target}")

    def bridge_class(self) -> str:
        if self.bridge_class_override in VALID_BRIDGE_CLASSES:
            return self.bridge_class_override
        return bridge_class_for_hull(self.hull_id, self.role_class)

    def optics_status(self) -> str:
        if self.optics_health <= 0.0:
            return "DESTROYED"
        if not self.optics_online or self.optics_health < 0.35:
            return "OFFLINE"
        if self.optics_health < 0.70:
            return "DEGRADED"
        return "NOMINAL"

    def effective_cam_wall_mode(self) -> str:
        if self.optics_status() in ("OFFLINE", "DESTROYED"):
            return "SYNTHETIC_WIRE"
        return self.cam_wall_mode

    def set_bridge_shutter(self, closed) -> bool:
        bcls = self.bridge_class()
        if bcls == "LARGE_CIC":
            raise ValueError("bridge_already_windowless")
        if bcls != "MEDIUM_DECK":
            raise ValueError("no_bridge_shutters")
        self.bridge_shutter_closed = (not self.bridge_shutter_closed) if closed is None else bool(closed)
        return self.bridge_shutter_closed

    def set_cam_wall_mode(self, mode) -> str:
        if self.bridge_class() == "SMALL_CANOPY":
            raise ValueError("no_synthetic_wall")
        key = str(mode or "").strip().upper()
        resolved = CAM_WALL_ALIASES.get(key)
        if resolved is None:
            raise ValueError(f"unknown_cam_wall_mode:{mode}")
        self.cam_wall_mode = resolved
        return self.effective_cam_wall_mode()

    def effective_max_safe_g(self) -> float:
        return float(self.max_safe_g) * (1.75 if self.juice_active_ticks > 0 else 1.0)

    def inject_juice(self) -> tuple[bool, str]:
        if self.juice_doses <= 0:
            return False, "juice_empty"
        self.juice_doses -= 1
        self.juice_active_ticks = max(self.juice_active_ticks, 240)
        self.stim_load = clamp(self.stim_load + 0.36, 0.0, 1.0)
        self.stim_cooldown_ticks = 20
        if self.stim_load >= 0.99:
            self.crew_stress = max(self.crew_stress, 0.99)
            self.g_loc_active = True
            return True, "stim_overdose_gloc"
        return True, "juice_injected"

    def snapshot_dict(self):
        out = {
            "physics_model": self.physics_model,
            "mass_kg": self.mass_kg,
            "dry_mass_kg": self.dry_mass_kg,
            "main_fuel_kg": self.main_fuel_kg,
            "rcs_fuel_kg": self.rcs_fuel_kg,
            "remaining_dv_mps": self.remaining_dv_mps,
            "reactor_cap": self.reactor_cap,
            "reactor_mw": self.reactor_max_mw * self.reactor_cap * self.reactor_health,
            "reactor_health": self.reactor_health,
            "bus_split": dict(self.bus_split),
            "bus_drive_mw": self.bus_mw("drive"),
            "bus_coolant_mw": self.bus_mw("coolant"),
            "bus_sensors_mw": self.bus_mw("sensors"),
            "bus_pd_mw": self.bus_mw("pd"),
            "radiator_mode": self.radiator_mode,
            "radiator_deployed": self.radiator_deployed,
            "radiator_health": self.radiator_health,
            "heatsink_temp_k": self.heatsink_temp_k,
            "heatsink_max_k": self.heatsink_max_k,
            "drive_temp_k": self.drive_temp_k,
            "t_warn_k": self.t_warn_k,
            "t_trip_k": self.t_trip_k,
            "thermal_limit": self.thermal_limit_fraction(),
            "thermal_trip": self.thermal_trip,
            "overdrive": self.overdrive,
            "hud_bus_online": self.hud_bus_online,
            "sensors_online": self.sensors_online,
            "optics_status": self.optics_status(),
            "bridge_class": self.bridge_class(),
            "bridge_shutter_closed": bool(self.bridge_shutter_closed),
            "cam_wall_mode": self.effective_cam_wall_mode(),
            "jammer_enabled": bool(self.jammer_enabled),
            "jammer_active": bool(self.jammer_active()),
            "jammer_mw": float(self.jammer_mw),
            "sas_enabled": self.sas_enabled,
            "accel_g": self.last_accel_g,
            "max_safe_g": self.max_safe_g,
            "effective_max_safe_g": round(self.effective_max_safe_g(), 2),
            "crew_stress": self.crew_stress,
            "g_loc_active": self.g_loc_active,
            "juice_doses": int(self.juice_doses),
            "juice_doses_cap": int(self.juice_doses_cap),
            "juice_active": bool(self.juice_active_ticks > 0),
            "juice_active_ticks": int(self.juice_active_ticks),
            "stim_load": round(float(self.stim_load), 3),
            "stim_cooldown_ticks": int(self.stim_cooldown_ticks),
            "main_max_n": self.main_max_n,
            "active_patch": dict(self.active_patch) if self.active_patch else None,
            "pd_capacitor_mj": self.pd_capacitor_mj,
            "pd_ammo": self.pd_ammo,
            "cm_ammo": self.cm_ammo,
            "weapon_mount": self.weapon_mount,
            "weapon_gimbal_deg": self.weapon_gimbal_deg,
            "railgun_ammo": self.railgun_ammo,
            "railgun_ammo_cap": self.railgun_ammo_cap,
            "railgun_damage": self.railgun_damage,
            "torpedo_ammo": self.torpedo_ammo,
            "torpedo_ammo_cap": self.torpedo_ammo_cap,
            "pd_ammo_cap": self.pd_ammo_cap,
            "cm_ammo_cap": self.cm_ammo_cap,
            "probe_ammo": int(self.probe_ammo),
            "probe_ammo_cap": int(self.probe_ammo_cap),
            "spare_parts": int(self.spare_parts),
            "spare_parts_cap": int(self.spare_parts_cap),
            "hull_id": self.hull_id,
            "role_class": self.role_class,
            "loadout_id": self.loadout_id,
            "cargo_cap_kg": self.cargo_cap_kg,
            "cargo_kg": self.cargo_kg,
            "main_fuel_cap_kg": self.main_fuel_cap_kg,
            "rcs_fuel_cap_kg": self.rcs_fuel_cap_kg,
            "hardpoints": dict(self.hardpoints),
            "banks": {k: b.to_dict() for k, b in self.banks.items()},
        }
        if self.unlimited_rcs:
            out["unlimited_rcs"] = True
        if abs(self.last_temp_rate_ks) >= 0.01:
            out["drive_temp_rate_ks"] = round(float(self.last_temp_rate_ks), 2)
        if self.ordnance_family:
            out["ordnance_family"] = self.ordnance_family
            out["ordnance_variant"] = self.ordnance_variant
            out["ordnance_ammo"] = int(self.ordnance_ammo)
            out["ordnance_ammo_cap"] = int(self.ordnance_ammo_cap)
        if self.visual_model:
            out["visual_model"] = self.visual_model
        return out
