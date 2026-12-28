"""Classified long-duration interval engineering & real offline vulnerability (PU-05, A06, A16, A30, D03)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from .crew_envelope import G0_MPS2, crew_stress_rate_per_s
from .propulsion import PROPULSION_PROFILES, PropulsionProfile

STEFAN_BOLTZMANN = 5.670374419e-8
FUSION_PELLET_RATIO = 0.002  # 2 g D-He3 fusion pellets per 1 kg water reaction mass on fusion drives

# Explicit TDD §5.5 subsystem law classification
ENGINEERING_CLASSIFICATION: dict[str, str] = {
    "main_propellant": "analytic",
    "rcs_propellant": "analytic",
    "life_support_o2": "analytic",
    "life_support_water": "analytic",
    "life_support_food": "analytic",
    "battery_balance": "analytic",
    "restart_cooldown": "analytic",
    "thermal_radiative": "numeric",
    "wear_and_overheat_damage": "numeric",
    "compartment_fire_and_combat": "active_only",
}


@dataclass
class ShipEngineeringState:
    """Authoritative ship resource & thermal state whose total mass is ALWAYS derived from stores."""

    dry_mass_kg: float = 3_800.0
    cargo_mass_kg: float = 0.0
    passenger_mass_kg: float = 0.0
    cargo_cap_kg: float = 2_000.0
    main_fuel_kg: float = 900.0
    main_fuel_cap_kg: float = 1_200.0
    fusion_pellets_kg: float = 12.0
    fusion_pellets_cap_kg: float = 12.0
    rcs_fuel_kg: float = 120.0
    rcs_fuel_cap_kg: float = 150.0
    battery_j: float = 40_000_000.0
    battery_cap_j: float = 50_000_000.0
    reactor_power_w: float = 500_000.0
    hotel_load_w: float = 12_000.0
    temp_k: float = 310.0
    t_ambient_k: float = 285.0
    t_warn_k: float = 780.0
    t_trip_k: float = 950.0
    t_destroy_k: float = 1350.0
    heat_capacity_j_k: float = 420_000.0
    radiator_area_m2: float = 28.0
    radiator_deployed: bool = True
    radiator_emissivity: float = 0.88
    o2_kg: float = 80.0
    o2_cap_kg: float = 100.0
    o2_consumption_kg_s: float = 0.00003   # ~2.6 kg/day for 3-person crew
    o2_leak_kg_s: float = 0.0              # >0 when hull breached -> genuine offline depletion!
    water_kg: float = 120.0
    water_cap_kg: float = 150.0
    food_kg: float = 90.0
    food_cap_kg: float = 120.0
    medical_kg: float = 20.0
    medical_cap_kg: float = 30.0
    wear: float = 0.0
    drive_wear: float = 0.0
    reactor_wear: float = 0.0
    rcs_wear: float = 0.0
    life_support_wear: float = 0.0
    operating_hours: float = 0.0
    thermal_stress_hours: float = 0.0
    high_g_hours: float = 0.0
    structural_fatigue: float = 0.0
    radiation_dose_msv: float = 0.0
    engineering_practice: str = "BALANCED"  # CONSERVATIVE | BALANCED | OVERDRIVE
    hull_integrity: float = 1.0
    thermal_tripped: bool = False
    cooldown_s: float = 0.0
    life_support_depleted: bool = False
    destroyed: bool = False
    destroy_reason: str | None = None
    max_safe_g: float = 1.0
    crew_stress: float = 0.0
    g_loc_active: bool = False
    last_accel_g: float = 0.0
    juice_timer_s: float = 0.0
    stim_load: float = 0.0

    @property
    def total_mass_kg(self) -> float:
        return max(
            1.0,
            float(self.dry_mass_kg)
            + float(self.cargo_mass_kg)
            + float(self.passenger_mass_kg)
            + float(self.main_fuel_kg)
            + float(self.rcs_fuel_kg)
            + float(self.o2_kg),
        )

    def thermal_derate(self) -> float:
        if self.thermal_tripped or self.temp_k >= self.t_trip_k:
            return 0.0
        if self.temp_k <= self.t_warn_k:
            return 1.0
        span = max(1.0, self.t_trip_k - self.t_warn_k)
        return max(0.0, min(1.0, 1.0 - (self.temp_k - self.t_warn_k) / span))

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_mass_kg": self.dry_mass_kg,
            "cargo_mass_kg": self.cargo_mass_kg,
            "passenger_mass_kg": round(float(self.passenger_mass_kg), 2),
            "cargo_cap_kg": self.cargo_cap_kg,
            "main_fuel_kg": self.main_fuel_kg,
            "main_fuel_cap_kg": self.main_fuel_cap_kg,
            "fusion_pellets_kg": round(float(self.fusion_pellets_kg), 4),
            "fusion_pellets_cap_kg": round(float(self.fusion_pellets_cap_kg), 4),
            "rcs_fuel_kg": self.rcs_fuel_kg,
            "rcs_fuel_cap_kg": self.rcs_fuel_cap_kg,
            "total_mass_kg": self.total_mass_kg,
            "battery_j": self.battery_j,
            "battery_cap_j": self.battery_cap_j,
            "reactor_power_w": self.reactor_power_w,
            "hotel_load_w": self.hotel_load_w,
            "temp_k": self.temp_k,
            "t_ambient_k": self.t_ambient_k,
            "t_warn_k": self.t_warn_k,
            "t_trip_k": self.t_trip_k,
            "t_destroy_k": self.t_destroy_k,
            "heat_capacity_j_k": self.heat_capacity_j_k,
            "radiator_area_m2": self.radiator_area_m2,
            "radiator_deployed": self.radiator_deployed,
            "radiator_emissivity": self.radiator_emissivity,
            "o2_kg": self.o2_kg,
            "o2_cap_kg": self.o2_cap_kg,
            "o2_consumption_kg_s": self.o2_consumption_kg_s,
            "o2_leak_kg_s": self.o2_leak_kg_s,
            "water_kg": self.water_kg,
            "water_cap_kg": self.water_cap_kg,
            "food_kg": self.food_kg,
            "food_cap_kg": self.food_cap_kg,
            "medical_kg": self.medical_kg,
            "medical_cap_kg": self.medical_cap_kg,
            "wear": self.wear,
            "drive_wear": round(float(self.drive_wear), 6),
            "reactor_wear": round(float(self.reactor_wear), 6),
            "rcs_wear": round(float(self.rcs_wear), 6),
            "life_support_wear": round(float(self.life_support_wear), 6),
            "operating_hours": round(float(self.operating_hours), 4),
            "thermal_stress_hours": round(float(self.thermal_stress_hours), 4),
            "high_g_hours": round(float(self.high_g_hours), 4),
            "structural_fatigue": round(float(self.structural_fatigue), 6),
            "radiation_dose_msv": round(float(self.radiation_dose_msv), 3),
            "engineering_practice": str(self.engineering_practice),
            "hull_integrity": self.hull_integrity,
            "thermal_tripped": self.thermal_tripped,
            "cooldown_s": self.cooldown_s,
            "life_support_depleted": self.life_support_depleted,
            "destroyed": self.destroyed,
            "destroy_reason": self.destroy_reason,
            "max_safe_g": self.max_safe_g,
            "crew_stress": round(float(self.crew_stress), 6),
            "g_loc_active": bool(self.g_loc_active),
            "last_accel_g": round(float(self.last_accel_g), 4),
            "juice_timer_s": round(float(self.juice_timer_s), 2),
            "stim_load": round(float(self.stim_load), 4),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ShipEngineeringState":
        valid = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class EngineeringStepOutcome:
    dt_applied_s: float
    delivered_impulse_n_s: float
    consumed_main_fuel_kg: float
    consumed_rcs_fuel_kg: float
    events: list[dict[str, Any]] = field(default_factory=list)


def _radiative_cooling_w(state: ShipEngineeringState) -> float:
    area = state.radiator_area_m2 if state.radiator_deployed else state.radiator_area_m2 * 0.08
    t4 = max(0.0, state.temp_k) ** 4
    ta4 = max(0.0, state.t_ambient_k) ** 4
    # Stefan-Boltzmann two-sided panel rejection plus modest hull conduction
    return 2.0 * state.radiator_emissivity * STEFAN_BOLTZMANN * area * (t4 - ta4)


def advance_engineering_interval(
    state: ShipEngineeringState,
    dt_s: float,
    *,
    requested_thrust_n: float = 0.0,
    profile: PropulsionProfile | None = None,
    rcs_thrust_n: float = 0.0,
    external_heat_w: float = 0.0,
    substep_max_s: float = 5.0,
    max_main_fuel_spend_kg: float | None = None,
    enforce_crew_g_limit: bool = False,
) -> EngineeringStepOutcome:
    """Advance resources, thermal balance, O2/leaks & damage across half-open interval [t0, t1).

    Splits at exact threshold roots (fuel dry, approved spend cap, O2 empty, thermal trip/destroy)
    so stores never go negative, approved reserve/propellant limits are never overshot across a
    step, and analytic/interval stepping stays faithful to 60 Hz active ticking!
    """
    dt_rem = max(0.0, float(dt_s))
    if dt_rem <= 0.0 or state.destroyed:
        return EngineeringStepOutcome(0.0, 0.0, 0.0, 0.0, [])

    rcs_prof = PROPULSION_PROFILES["rcs_hydrazine"]
    spend_cap_kg: float | None = None if max_main_fuel_spend_kg is None else max(0.0, float(max_main_fuel_spend_kg))
    total_imp = 0.0
    total_main_kg = 0.0
    total_rcs_kg = 0.0
    dt_done = 0.0
    events: list[dict[str, Any]] = []

    while dt_rem > 1e-12 and not state.destroyed:
        main_budget_left = (
            state.main_fuel_kg
            if spend_cap_kg is None
            else min(state.main_fuel_kg, max(0.0, spend_cap_kg - total_main_kg))
        )
        eff_req_thrust = float(requested_thrust_n) if main_budget_left > 1e-12 else 0.0
        # Closed-form radiative equilibrium check for quiescent coasting (O(1) over 24h+ spans!)
        quiescent = (eff_req_thrust <= 0.0 and rcs_thrust_n <= 0.0 and external_heat_w <= 0.0)
        area_eff = state.radiator_area_m2 if state.radiator_deployed else state.radiator_area_m2 * 0.08
        rad_k = max(1e-18, 2.0 * state.radiator_emissivity * STEFAN_BOLTZMANN * area_eff)
        q_hotel = 0.15 * state.hotel_load_w
        t_eq = (max(0.0, state.t_ambient_k) ** 4 + q_hotel / rad_k) ** 0.25
        analytic_cool = quiescent and (not state.thermal_tripped) and (state.temp_k < state.t_warn_k) and (t_eq < state.t_warn_k)

        if analytic_cool:
            # Exact O(1) jump to earliest resource/cooldown root with exponential radiative relaxation
            h = dt_rem
            if state.cooldown_s > 0.0 and state.cooldown_s < h:
                h = state.cooldown_s
            o2_rate = max(0.0, state.o2_consumption_kg_s + state.o2_leak_kg_s)
            if o2_rate > 0.0 and state.o2_kg > 1e-12:
                t_o2 = state.o2_kg / o2_rate
                if t_o2 < h:
                    h = t_o2
        else:
            # Keep 5s resolution during thermal transients/warnings; allow larger steady steps far below t_warn_k
            q_guess = float(external_heat_w) + q_hotel
            if profile is not None and eff_req_thrust > 0.0:
                q_guess += profile.waste_heat_w(min(eff_req_thrust, float(profile.max_thrust_n)))
            t_eq_guess = (max(0.0, state.t_ambient_k) ** 4 + q_guess / rad_k) ** 0.25
            steady_safe = (
                not state.thermal_tripped
                and state.temp_k < state.t_warn_k - 80.0
                and t_eq_guess < state.t_warn_k - 80.0
                and abs(state.temp_k - t_eq_guess) <= 6.0
            )
            eff_sub = max(float(substep_max_s), 600.0) if steady_safe else float(substep_max_s)
            h = min(dt_rem, eff_sub)

        # Cooldown decay
        if state.cooldown_s > 0.0:
            state.cooldown_s = max(0.0, state.cooldown_s - h)

        # Thermal trip recovery hysteresis (cool 80 K below trip before reset)
        if state.thermal_tripped and state.temp_k <= state.t_trip_k - 80.0:
            state.thermal_tripped = False
            events.append({"kind": "thermal_recovered", "temp_k": state.temp_k})

        # Determine physically deliverable thrust bounded by reactor+battery power, thermal derate & fuel/budget
        f_deliv = 0.0
        mdot_main = 0.0
        if profile is not None and eff_req_thrust > 0.0 and main_budget_left > 1e-12 and not state.thermal_tripped:
            max_bat_rate_w = max(0.0, state.battery_cap_j) / 60.0
            bat_power_w = min(state.battery_j / max(h, 1.0), max_bat_rate_w)
            avail_power = state.reactor_power_w + bat_power_w
            f_cap = profile.max_available_thrust_n(
                available_power_w=max(0.0, avail_power - state.hotel_load_w),
                mass_kg=state.total_mass_kg,
                thermal_derate=state.thermal_derate(),
            )
            practice = str(getattr(state, "engineering_practice", "BALANCED")).upper()
            practice_cap_mult = 0.78 if practice == "CONSERVATIVE" else 1.0
            wear_eff_mult = 1.0 - 0.30 * max(0.0, float(getattr(state, "drive_wear", 0.0)) - 0.35)
            is_fusion_drive = str(getattr(profile, "family", "")).upper() in ("FUSION_TORCH", "EPSTEIN_TORCH")
            pellet_derate = 1.0
            if is_fusion_drive and float(getattr(state, "fusion_pellets_kg", 12.0)) <= 1e-9:
                pellet_derate = 0.15
                if not any(e.get("kind") == "fusion_pellets_exhausted" for e in events):
                    events.append({"kind": "fusion_pellets_exhausted"})
            f_deliv = min(eff_req_thrust, f_cap * practice_cap_mult * max(0.55, wear_eff_mult) * pellet_derate)
            if enforce_crew_g_limit and state.g_loc_active:
                f_gloc_cap = max(0.0, state.total_mass_kg * max(0.1, float(state.max_safe_g)) * G0_MPS2 * 0.25)
                f_deliv = min(f_deliv, f_gloc_cap)
            mdot_main = profile.mass_flow_kg_s(f_deliv)
            if mdot_main > 0.0:
                t_dry = main_budget_left / mdot_main
                if t_dry < h - 1e-12:
                    h = max(1e-9, t_dry)

        # RCS consumption root check
        f_rcs = 0.0
        mdot_rcs = 0.0
        if rcs_thrust_n > 0.0 and state.rcs_fuel_kg > 1e-12:
            f_rcs = min(float(rcs_thrust_n), rcs_prof.max_thrust_n)
            mdot_rcs = rcs_prof.mass_flow_kg_s(f_rcs)
            if mdot_rcs > 0.0:
                t_rcs_dry = state.rcs_fuel_kg / mdot_rcs
                if t_rcs_dry < h - 1e-12:
                    h = max(1e-9, t_rcs_dry)

        # O2 consumption + compartment leak root check
        o2_rate = max(0.0, state.o2_consumption_kg_s + state.o2_leak_kg_s)
        if o2_rate > 0.0 and state.o2_kg > 1e-12:
            t_o2_dry = state.o2_kg / o2_rate
            if t_o2_dry < h - 1e-12:
                h = max(1e-9, t_o2_dry)

        # Apply exact propellant debits (strictly non-negative and bounded by spend_cap_kg)
        used_main = min(main_budget_left, mdot_main * h)
        if mdot_main > 0.0 and used_main < mdot_main * h:
            eff_h = used_main / mdot_main
            total_imp += f_deliv * eff_h
        else:
            total_imp += f_deliv * h
        state.main_fuel_kg = max(0.0, state.main_fuel_kg - used_main)
        total_main_kg += used_main
        if profile is not None and used_main > 0.0 and str(getattr(profile, "family", "")).upper() in ("FUSION_TORCH", "EPSTEIN_TORCH"):
            pel_before = float(getattr(state, "fusion_pellets_kg", 12.0))
            if pel_before > 0.0:
                pel_used = min(pel_before, used_main * FUSION_PELLET_RATIO)
                state.fusion_pellets_kg = max(0.0, pel_before - pel_used)
                if state.fusion_pellets_kg <= 1e-9:
                    state.fusion_pellets_kg = 0.0
                    if not any(e.get("kind") == "fusion_pellets_exhausted" for e in events):
                        events.append({"kind": "fusion_pellets_exhausted"})
        if mdot_main > 0.0 and state.main_fuel_kg <= 1e-12:
            state.main_fuel_kg = 0.0
            events.append({"kind": "main_fuel_exhausted"})

        used_rcs = min(state.rcs_fuel_kg, mdot_rcs * h)
        state.rcs_fuel_kg = max(0.0, state.rcs_fuel_kg - used_rcs)
        total_rcs_kg += used_rcs
        if mdot_rcs > 0.0 and state.rcs_fuel_kg <= 1e-12:
            state.rcs_fuel_kg = 0.0
            events.append({"kind": "rcs_fuel_exhausted"})

        # Power / battery balance
        p_draw = state.hotel_load_w + (profile.electric_power_draw_w(f_deliv) if profile is not None else 0.0)
        net_p = state.reactor_power_w - p_draw
        state.battery_j = max(0.0, min(state.battery_cap_j, state.battery_j + net_p * h))

        # Thermal balance (closed-form radiative relaxation during quiescent coast; stiffness-safe RK2 / Backward-Euler)
        c_th = max(1.0, state.heat_capacity_j_k)
        if analytic_cool:
            t_mid = 0.5 * (state.temp_k + t_eq)
            tau = c_th / max(1e-12, 4.0 * rad_k * (t_mid ** 3))
            state.temp_k = t_eq + (state.temp_k - t_eq) * math.exp(-h / tau)
        else:
            q_in = float(external_heat_w) + q_hotel
            if profile is not None and f_deliv > 0.0:
                q_in += profile.waste_heat_w(f_deliv)
            t_eq_step = (max(0.0, state.t_ambient_k) ** 4 + q_in / rad_k) ** 0.25
            t_scale = max(state.temp_k, t_eq_step, 1.0)
            tau_rad = c_th / max(1e-12, 4.0 * rad_k * (t_scale ** 3))
            n_sub = max(1, int(math.ceil(h / max(1e-3, 0.2 * tau_rad))))
            if n_sub <= 16:
                dt_sub = h / float(n_sub)
                for _ in range(n_sub):
                    t0 = state.temp_k
                    dt_k1 = (q_in - _radiative_cooling_w(state)) / c_th
                    state.temp_k = max(2.7, t0 + 0.5 * dt_sub * dt_k1)
                    dt_k2 = (q_in - _radiative_cooling_w(state)) / c_th
                    state.temp_k = max(2.7, t0 + dt_sub * dt_k2)
            else:
                # Stiff unconditionally-stable Backward Euler Newton solve (zero explicit oscillation)
                rad_coeff = (2.0 * state.radiator_emissivity * STEFAN_BOLTZMANN * area_eff) / c_th
                rhs = state.temp_k + h * (q_in / c_th + rad_coeff * (max(0.0, state.t_ambient_k) ** 4))
                t_g = min(max(state.temp_k, t_eq_step), t_eq_step) if state.temp_k == t_eq_step else max(2.7, 0.5 * (state.temp_k + t_eq_step))
                for _ in range(8):
                    f_val = t_g + h * rad_coeff * (t_g ** 4) - rhs
                    df_val = 1.0 + 4.0 * h * rad_coeff * (t_g ** 3)
                    t_nxt = max(2.7, t_g - f_val / max(1e-12, df_val))
                    if abs(t_nxt - t_g) <= 1e-6:
                        t_g = t_nxt
                        break
                    t_g = t_nxt
                state.temp_k = t_g

        if not state.thermal_tripped and state.temp_k >= state.t_trip_k:
            state.thermal_tripped = True
            events.append({"kind": "thermal_trip", "temp_k": state.temp_k})

        if state.temp_k >= state.t_destroy_k:
            # Sustained extreme overheat degrades hull and can destroy ship even offline!
            dmg = min(1.0, ((state.temp_k - state.t_destroy_k) / 400.0 + 0.05) * (h / 60.0))
            state.hull_integrity = max(0.0, state.hull_integrity - dmg)
            if state.hull_integrity <= 0.0:
                state.destroyed = True
                state.destroy_reason = "offline_thermal_meltdown"
                events.append({"kind": "entity_destroyed", "reason": "offline_thermal_meltdown", "temp_k": state.temp_k})

        # Life support O2 depletion (offline vulnerability!)
        if o2_rate > 0.0 and state.o2_kg > 0.0:
            state.o2_kg = max(0.0, state.o2_kg - o2_rate * h)
            if state.o2_kg <= 1e-12 and not state.life_support_depleted:
                state.o2_kg = 0.0
                state.life_support_depleted = True
                events.append({"kind": "life_support_o2_depleted"})

        # Operational wear derived from operating hours, engineering practice, thermal stress & high-G duty (Phase 2 · ADR-164)
        practice_u = str(getattr(state, "engineering_practice", "BALANCED")).upper()
        practice_wear_mult = 0.45 if practice_u == "CONSERVATIVE" else (2.35 if practice_u == "OVERDRIVE" else 1.0)
        h_hours = h / 3_600.0
        state.operating_hours = float(getattr(state, "operating_hours", 0.0)) + h_hours
        accel_g_step = (f_deliv / max(1.0, state.total_mass_kg)) / G0_MPS2
        hot_margin = max(0.0, float(state.temp_k) - (float(state.t_warn_k) - 180.0))
        thermal_mult = 1.0 + (3.2 * hot_margin / 200.0) + (0.45 if not state.radiator_deployed and f_deliv > 0.0 else 0.0)
        if hot_margin > 20.0:
            state.thermal_stress_hours = float(getattr(state, "thermal_stress_hours", 0.0)) + h_hours
        if accel_g_step > 1.25:
            state.high_g_hours = float(getattr(state, "high_g_hours", 0.0)) + h_hours
        if accel_g_step > 2.0:
            g_excess = accel_g_step - 2.0
            state.structural_fatigue = min(1.0, float(getattr(state, "structural_fatigue", 0.0)) + (g_excess ** 1.35) * 0.08 * h_hours)
        g_wear_mult = 1.0 + max(0.0, accel_g_step - 1.0) * 0.55
        if f_deliv > 0.0 and profile is not None:
            thrust_frac = min(1.5, f_deliv / max(1.0, float(profile.max_thrust_n)))
            burn_frac = h / max(1.0, float(profile.max_continuous_burn_s))
            d_drive = burn_frac * 0.018 * (0.5 + 0.5 * thrust_frac) * practice_wear_mult * thermal_mult * g_wear_mult
            d_reactor = burn_frac * 0.010 * practice_wear_mult * thermal_mult
            state.drive_wear = min(1.0, float(getattr(state, "drive_wear", 0.0)) + d_drive)
            state.reactor_wear = min(1.0, float(getattr(state, "reactor_wear", 0.0)) + d_reactor)
        if f_rcs > 0.0:
            state.rcs_wear = min(1.0, float(getattr(state, "rcs_wear", 0.0)) + (h / 3_600.0) * 0.012 * practice_wear_mult)
        ls_leak_mult = 2.5 if float(state.o2_leak_kg_s) > 1e-6 else 1.0
        state.life_support_wear = min(1.0, float(getattr(state, "life_support_wear", 0.0)) + (h_hours / 720.0) * 0.08 * ls_leak_mult)
        state.wear = min(
            1.0,
            max(
                float(state.wear),
                round(
                    0.45 * float(getattr(state, "drive_wear", 0.0))
                    + 0.25 * float(getattr(state, "reactor_wear", 0.0))
                    + 0.15 * float(getattr(state, "rcs_wear", 0.0))
                    + 0.15 * float(getattr(state, "life_support_wear", 0.0)),
                    6,
                ),
            ),
        )

        # Authoritative crew acceleration stress & recovery curve (G-Juice multiplies safe G by 1.75x while active)
        eff_safe_g = float(state.max_safe_g) * (1.75 if float(state.juice_timer_s) > 0.0 else 1.0)
        state.last_accel_g = accel_g_step
        stress_rate = crew_stress_rate_per_s(accel_g_step, max_safe_g=eff_safe_g)
        state.crew_stress = max(0.0, min(1.0, float(state.crew_stress) + stress_rate * h))
        if float(state.juice_timer_s) > 0.0:
            state.juice_timer_s = max(0.0, float(state.juice_timer_s) - h)
        if float(state.stim_load) > 0.0:
            state.stim_load = max(0.0, float(state.stim_load) - 0.002 * h)
        if not state.g_loc_active and state.crew_stress >= 0.99:
            state.g_loc_active = True
            events.append({"kind": "crew_g_loc", "crew_stress": round(state.crew_stress, 4), "accel_g": round(accel_g_step, 3)})
        elif state.g_loc_active and state.crew_stress <= 0.65:
            state.g_loc_active = False
            events.append({"kind": "crew_g_loc_recovered", "crew_stress": round(state.crew_stress, 4)})

        dt_rem -= h
        dt_done += h

    return EngineeringStepOutcome(
        dt_applied_s=dt_done,
        delivered_impulse_n_s=total_imp,
        consumed_main_fuel_kg=total_main_kg,
        consumed_rcs_fuel_kg=total_rcs_kg,
        events=events,
    )
