"""Declarative multi-drive propulsion profiles, rocket equation & physical ceilings (PU-05, A08, A30)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

G0_MPS2 = 9.80665
C_MPS = 299_792_458.0
NON_RELATIVISTIC_SPEED_LIMIT_MPS = 0.01 * C_MPS  # 2,997,924.58 m/s (~1% c ceiling, TDD §5)


@dataclass(frozen=True)
class PropulsionProfile:
    """Declarative propulsion specification obeying m_dot = F / v_e and jet-power limits."""

    profile_id: str
    family: str  # CHEMICAL | ELECTRIC | NUCLEAR_THERMAL | FUSION_TORCH | EPSTEIN_TORCH | RCS
    name: str
    max_thrust_n: float
    isp_s: float
    min_throttle: float = 0.0
    max_power_w: float = 0.0          # >0 for power-bounded drives (electric / fusion)
    jet_efficiency: float = 1.0       # eta in F <= 2*eta*P / v_e
    heat_fraction: float = 0.05       # Waste heat fraction of jet power dumped into ship thermal sink
    max_continuous_burn_s: float = 3600.0
    restart_cooldown_s: float = 0.0
    max_accel_g: float = 6.0
    propellant_kind: str = "reaction_mass"
    spec_version: str = "pu-drive-v1"

    @property
    def exhaust_velocity_mps(self) -> float:
        return float(self.isp_s) * G0_MPS2

    @property
    def full_mass_flow_kg_s(self) -> float:
        return float(self.max_thrust_n) / self.exhaust_velocity_mps

    def max_available_thrust_n(
        self,
        *,
        available_power_w: float | None = None,
        mass_kg: float | None = None,
        thermal_derate: float = 1.0,
    ) -> float:
        """Compute physically deliverable thrust bounded by power, G-limit and thermal derate."""
        f = float(self.max_thrust_n) * max(0.0, min(1.0, float(thermal_derate)))
        if self.family == "ELECTRIC" and self.max_power_w > 0.0:
            p_avail = self.max_power_w if available_power_w is None else min(self.max_power_w, max(0.0, float(available_power_w)))
            # Exact electric rocket jet power law: P_jet = 0.5 * F * v_e <= eta * P_avail
            f_pow = (2.0 * self.jet_efficiency * p_avail) / self.exhaust_velocity_mps
            f = min(f, f_pow)
        elif self.max_power_w > 0.0 and available_power_w is not None:
            ratio = max(0.0, min(1.0, float(available_power_w) / self.max_power_w))
            f *= ratio
        if mass_kg is not None and mass_kg > 0.0 and self.max_accel_g > 0.0:
            f = min(f, float(mass_kg) * self.max_accel_g * G0_MPS2)
        return max(0.0, f)

    def mass_flow_kg_s(self, thrust_n: float) -> float:
        f = max(0.0, float(thrust_n))
        return f / self.exhaust_velocity_mps

    def waste_heat_w(self, thrust_n: float) -> float:
        f = max(0.0, float(thrust_n))
        jet_power_w = 0.5 * f * self.exhaust_velocity_mps
        return jet_power_w * float(self.heat_fraction)

    def electric_power_draw_w(self, thrust_n: float) -> float:
        f = max(0.0, float(thrust_n))
        if f <= 0.0 or self.max_power_w <= 0.0:
            return 0.0
        if self.family == "ELECTRIC":
            return (0.5 * f * self.exhaust_velocity_mps) / max(1e-6, self.jet_efficiency)
        return self.max_power_w * min(1.0, f / max(1e-6, self.max_thrust_n))

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "family": self.family,
            "name": self.name,
            "max_thrust_n": self.max_thrust_n,
            "isp_s": self.isp_s,
            "exhaust_velocity_mps": self.exhaust_velocity_mps,
            "min_throttle": self.min_throttle,
            "max_power_w": self.max_power_w,
            "jet_efficiency": self.jet_efficiency,
            "heat_fraction": self.heat_fraction,
            "max_continuous_burn_s": self.max_continuous_burn_s,
            "restart_cooldown_s": self.restart_cooldown_s,
            "max_accel_g": self.max_accel_g,
            "propellant_kind": self.propellant_kind,
            "spec_version": self.spec_version,
        }


PROPULSION_PROFILES: dict[str, PropulsionProfile] = {
    "chemical_high_thrust": PropulsionProfile(
        profile_id="chemical_high_thrust",
        family="CHEMICAL",
        name="Methalox Bell Thruster",
        max_thrust_n=60_000.0,
        isp_s=380.0,
        min_throttle=0.05,
        max_power_w=0.0,
        jet_efficiency=0.95,
        heat_fraction=0.015,
        max_continuous_burn_s=900.0,
        restart_cooldown_s=5.0,
        max_accel_g=4.0,
        propellant_kind="methalox",
    ),
    "ceres_courier_ntr": PropulsionProfile(
        profile_id="ceres_courier_ntr",
        family="NUCLEAR_THERMAL",
        name="Ceres Courier NTR-18",
        max_thrust_n=1_800.0,
        isp_s=900.0,
        min_throttle=0.05,
        max_power_w=120_000.0,
        jet_efficiency=0.90,
        heat_fraction=0.012,
        max_continuous_burn_s=7200.0,
        restart_cooldown_s=10.0,
        max_accel_g=1.5,
        propellant_kind="lh2_reaction_mass",
    ),
    "nuclear_thermal": PropulsionProfile(
        profile_id="nuclear_thermal",
        family="NUCLEAR_THERMAL",
        name="Pebble-Bed NTR-24",
        max_thrust_n=24_000.0,
        isp_s=920.0,
        min_throttle=0.10,
        max_power_w=400_000.0,
        jet_efficiency=0.90,
        heat_fraction=0.018,
        max_continuous_burn_s=3600.0,
        restart_cooldown_s=30.0,
        max_accel_g=2.5,
        propellant_kind="lh2_reaction_mass",
    ),
    "electric_ion": PropulsionProfile(
        profile_id="electric_ion",
        family="ELECTRIC",
        name="Hall-MPD Ion Array",
        max_thrust_n=12.0,
        isp_s=3_800.0,
        min_throttle=0.02,
        max_power_w=320_000.0,
        jet_efficiency=0.70,
        heat_fraction=0.12,
        max_continuous_burn_s=86_400.0 * 30.0,
        restart_cooldown_s=0.0,
        max_accel_g=0.2,
        propellant_kind="xenon_argon",
    ),
    "fusion_torch": PropulsionProfile(
        profile_id="fusion_torch",
        family="FUSION_TORCH",
        name="Epstein-Class D-He3 Torch",
        max_thrust_n=180_000.0,
        isp_s=22_000.0,
        min_throttle=0.02,
        max_power_w=60_000_000.0,
        jet_efficiency=0.88,
        heat_fraction=0.004,
        max_continuous_burn_s=86_400.0 * 7.0,
        restart_cooldown_s=15.0,
        max_accel_g=3.0,
        propellant_kind="fusion_pellets_water",
    ),
    "epstein_torch": PropulsionProfile(
        profile_id="epstein_torch",
        family="EPSTEIN_TORCH",
        name="Epstein Inertial Fusion Torch",
        max_thrust_n=180_000.0,
        isp_s=300_000.0,
        min_throttle=0.01,
        max_power_w=120_000_000.0,
        jet_efficiency=0.92,
        heat_fraction=0.00004,
        max_continuous_burn_s=86_400.0 * 14.0,
        restart_cooldown_s=10.0,
        max_accel_g=2.5,
        propellant_kind="reaction_mass_water",
    ),
    "rcs_hydrazine": PropulsionProfile(
        profile_id="rcs_hydrazine",
        family="RCS",
        name="Monopropellant RCS Thrusters",
        max_thrust_n=400.0,
        isp_s=240.0,
        min_throttle=0.0,
        max_power_w=0.0,
        jet_efficiency=0.95,
        heat_fraction=0.01,
        max_continuous_burn_s=600.0,
        restart_cooldown_s=0.0,
        max_accel_g=1.0,
        propellant_kind="rcs_monoprop",
    ),
}


REFITTABLE_DRIVE_PROFILES: tuple[str, ...] = ("epstein_torch", "fusion_torch", "ceres_courier_ntr")
DRIVE_REFIT_COST_MINOR: int = 25_000  # 250.00 Cr zero-sum drydock bay refit fee


def is_valid_propulsion_profile(profile_id: str) -> bool:
    """Return True if `profile_id` is a stock drive or a validated Creation Suite custom drive."""
    pid = str(profile_id or "").strip()
    if pid in PROPULSION_PROFILES:
        return True
    from ..creation.registry import get_content_registry
    return get_content_registry().get_custom_propulsion_profile(pid) is not None


def list_refittable_drive_profiles() -> tuple[str, ...]:
    """Return stock drydock-refittable drives plus all user-authored Creation Suite drives."""
    from ..creation.registry import get_content_registry
    return REFITTABLE_DRIVE_PROFILES + get_content_registry().list_custom_engine_ids()


def is_refittable_drive_profile(profile_id: str) -> bool:
    return str(profile_id or "").strip() in list_refittable_drive_profiles()


def starter_engineering_specs_for_drive(
    profile_id: str,
    hull_spec: dict[str, Any] | None = None,
) -> dict[str, float]:
    """Return balanced hull/tank/reactor/radiator specs paired with a propulsion profile (ADR-093, ADR-095)."""
    pid = str(profile_id or "ceres_courier_ntr").strip()
    prof = PROPULSION_PROFILES.get(pid)
    if prof is None and is_valid_propulsion_profile(pid):
        prof = get_propulsion_profile(pid)

    fam = prof.family if prof is not None else ""
    if pid == "epstein_torch" or fam == "EPSTEIN_TORCH":
        specs: dict[str, float] = {
            "dry_mass_kg": 4_200.0,
            "main_fuel_kg": 2_800.0,
            "main_fuel_cap_kg": 2_800.0,
            "rcs_fuel_kg": 150.0,
            "rcs_fuel_cap_kg": 150.0,
            "reactor_power_w": 125_000_000.0,
            "radiator_area_m2": 240.0,
        }
    elif pid == "fusion_torch" or fam == "FUSION_TORCH":
        specs = {
            "dry_mass_kg": 4_000.0,
            "main_fuel_kg": 2_400.0,
            "main_fuel_cap_kg": 2_400.0,
            "rcs_fuel_kg": 140.0,
            "rcs_fuel_cap_kg": 150.0,
            "reactor_power_w": 75_000_000.0,
            "radiator_area_m2": 180.0,
        }
    else:
        specs = {
            "dry_mass_kg": 3_800.0,
            "main_fuel_kg": 620.0,
            "main_fuel_cap_kg": 1_200.0,
            "rcs_fuel_kg": 120.0,
            "rcs_fuel_cap_kg": 150.0,
            "reactor_power_w": 500_000.0,
            "radiator_area_m2": 40.0,
        }

    if prof is not None and prof.max_power_w > 0.0:
        specs["reactor_power_w"] = max(specs["reactor_power_w"], round(float(prof.max_power_w) * 1.05, 1))

    if isinstance(hull_spec, dict):
        hull_id = str(hull_spec.get("hull_id", "") or "").strip().lower()
        is_custom = not bool(hull_spec.get("is_stock", True))
        if is_custom:
            # Apply custom Shipyard Studio hull capacities cleanly for Persistent Universe spawns
            h_dry = float(hull_spec.get("dry_mass_kg", specs["dry_mass_kg"]))
            h_fuel_cap = max(float(hull_spec.get("main_fuel_cap_kg", 0.0)), specs["main_fuel_cap_kg"])
            h_rcs_cap = max(float(hull_spec.get("rcs_fuel_cap_kg", 0.0)), specs["rcs_fuel_cap_kg"])
            h_reac_w = max(specs["reactor_power_w"], float(hull_spec.get("reactor_max_mw", 10.0)) * 1_000_000.0)
            h_rad = max(specs["radiator_area_m2"], float(hull_spec.get("radiator_area_m2", 40.0)))
            h_cargo = max(2_000.0, float(hull_spec.get("cargo_cap_kg", 2_000.0)))
            specs.update({
                "dry_mass_kg": round(h_dry, 2),
                "main_fuel_kg": round(h_fuel_cap, 2),
                "main_fuel_cap_kg": round(h_fuel_cap, 2),
                "rcs_fuel_kg": round(h_rcs_cap, 2),
                "rcs_fuel_cap_kg": round(h_rcs_cap, 2),
                "reactor_power_w": round(h_reac_w, 1),
                "radiator_area_m2": round(h_rad, 2),
                "cargo_cap_kg": round(h_cargo, 2),
            })
            if hull_spec.get("max_safe_g") is not None:
                specs["max_safe_g"] = round(max(0.25, float(hull_spec["max_safe_g"])), 3)
        elif hull_id and hull_id != "lab_courier":
            # Honor real stock hull mass, cargo hold, structural G envelope, and role-scaled tanks (A6).
            h_dry = max(250.0, float(hull_spec.get("dry_mass_kg", specs["dry_mass_kg"])))
            h_cargo = max(40.0, float(hull_spec.get("cargo_cap_kg") if hull_spec.get("cargo_cap_kg") is not None else 2_000.0))
            role_cls = str(hull_spec.get("role_class", "") or "").strip().lower()
            is_torch = (pid in ("epstein_torch", "fusion_torch")) or (fam in ("EPSTEIN_TORCH", "FUSION_TORCH"))
            raw_fuel_cap = float(hull_spec.get("main_fuel_cap_kg", 0.0) or 0.0)
            raw_rcs_cap = float(hull_spec.get("rcs_fuel_cap_kg", 0.0) or 0.0)
            if role_cls in ("racing", "recon", "patrol") and h_dry < 900.0:
                # Keep light high-G racers/interceptors agile without bolting 2.8 t of courier ballast onto a 540 kg frame.
                h_fuel_cap = max(raw_fuel_cap, round(h_dry * (1.20 if is_torch else 0.70), 1))
                h_rcs_cap = max(raw_rcs_cap, 55.0)
            else:
                mass_scaled = round(h_dry * (0.75 if is_torch else 0.35) + h_cargo * (0.12 if is_torch else 0.06), 1)
                h_fuel_cap = min(9_000.0, max(specs["main_fuel_cap_kg"], raw_fuel_cap, mass_scaled))
                h_rcs_cap = max(specs["rcs_fuel_cap_kg"], raw_rcs_cap)
            h_reac_w = max(specs["reactor_power_w"], float(hull_spec.get("reactor_max_mw", 10.0)) * 1_000_000.0)
            h_rad = max(specs["radiator_area_m2"], float(hull_spec.get("radiator_area_m2", 40.0)))
            specs.update({
                "dry_mass_kg": round(h_dry, 2),
                "main_fuel_kg": round(h_fuel_cap, 2),
                "main_fuel_cap_kg": round(h_fuel_cap, 2),
                "rcs_fuel_kg": round(h_rcs_cap, 2),
                "rcs_fuel_cap_kg": round(h_rcs_cap, 2),
                "reactor_power_w": round(h_reac_w, 1),
                "radiator_area_m2": round(h_rad, 2),
                "cargo_cap_kg": round(h_cargo, 2),
            })
            if hull_spec.get("max_safe_g") is not None:
                specs["max_safe_g"] = round(max(0.25, float(hull_spec["max_safe_g"])), 3)
    return specs


def get_propulsion_profile(profile_id: str) -> PropulsionProfile:
    pid = str(profile_id)
    p = PROPULSION_PROFILES.get(pid)
    if p is not None:
        return p
    from ..creation.registry import get_content_registry
    custom = get_content_registry().get_custom_propulsion_profile(pid)
    if custom is not None:
        return custom
    raise KeyError(f"unknown_propulsion_profile:{profile_id}")


def tsiolkovsky_dv(m0_kg: float, mf_kg: float, isp_s: float) -> float:
    if m0_kg <= 0.0 or mf_kg <= 0.0 or mf_kg > m0_kg:
        return 0.0
    return float(isp_s) * G0_MPS2 * math.log(float(m0_kg) / float(mf_kg))


def propellant_required_kg(m0_kg: float, dv_mps: float, isp_s: float) -> float:
    if dv_mps <= 0.0 or m0_kg <= 0.0:
        return 0.0
    ve = float(isp_s) * G0_MPS2
    return float(m0_kg) * (1.0 - math.exp(-float(dv_mps) / ve))


def check_non_relativistic(speed_mps: float) -> bool:
    return math.isfinite(speed_mps) and abs(speed_mps) <= NON_RELATIVISTIC_SPEED_LIMIT_MPS
