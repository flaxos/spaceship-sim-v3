"""Deterministic Engineering Standby Policies for solo/delegated operation."""
from .motion import clamp

ENG_POLICIES = frozenset({"MANUAL", "THERMAL_SAFE", "COMBAT_POWER", "SILENT_SOAK", "SAFE_LIMP"})


class EngineeringStandby:
    def __init__(self):
        self.policy = "MANUAL"
        self.set_by_seat = None
        self.last_note = "manual control"
        self._last_state_key = None
        self._soak_warned = False

    def set_policy(self, policy, seat):
        upper = str(policy).upper()
        aliases = {
            "OFF": "MANUAL",
            "THERMAL": "THERMAL_SAFE",
            "COMBAT": "COMBAT_POWER",
            "SILENT": "SILENT_SOAK",
            "LIMP": "SAFE_LIMP",
        }
        upper = aliases.get(upper, upper)
        if upper not in ENG_POLICIES:
            raise ValueError(f"unknown_eng_policy:{policy}")
        self.policy = upper
        self.set_by_seat = seat if upper != "MANUAL" else None
        self._last_state_key = None
        self._soak_warned = False
        self.last_note = "manual control" if upper == "MANUAL" else f"standby:{upper.lower()}"
        return self.policy

    def yield_on_human_claim(self):
        """Yield Helm-delegated standby cleanly when a human claims Engineering."""
        if self.policy != "MANUAL" and self.set_by_seat != "engineering":
            prev = self.policy
            self.policy = "MANUAL"
            self.set_by_seat = None
            self.last_note = f"yielded {prev} to human engineering"
            return prev
        return None

    def step(self, tick, systems, policy_mode="TRACK_ONLY"):
        """Apply bounded deterministic adjustments inside Python step -> [(severity, code, text)]."""
        events = []
        if self.policy == "MANUAL":
            return events

        def note_once(key, severity, code, text):
            self.last_note = text
            if key != self._last_state_key:
                self._last_state_key = key
                events.append((severity, code, text))

        if self.policy == "THERMAL_SAFE":
            hot_drive = systems.drive_temp_k >= systems.t_warn_k - 60.0
            hot_sink = systems.heatsink_temp_k >= systems.heatsink_max_k - 60.0
            if not systems.radiator_deployed and (systems.drive_temp_k >= systems.ambient_k + 120.0 or hot_sink):
                systems.set_radiator_deploy(True)
                note_once("rad_open", "INFO", "eng_standby", "STANDBY: deployed radiators for cooling")
            if systems.thermal_trip and systems.drive_temp_k <= systems.t_reset_k and systems.heatsink_temp_k <= systems.heatsink_reset_k:
                systems.set_breaker("drive", "reset")
                systems.set_reactor_cap(1.0)
                systems.set_radiator_mode("BALANCED")
                systems.set_bus_split({"drive": 0.62, "rcs": 0.14, "coolant": 0.14, "sensors": 0.06, "pd": 0.04})
                note_once("auto_reset", "INFO", "eng_standby", "STANDBY: thermal breaker auto-reset below safe limit")
            elif hot_drive or hot_sink or systems.thermal_trip:
                systems.set_radiator_mode("COOL_PURGE")
                excess = max(0.0, systems.drive_temp_k - (systems.t_warn_k - 60.0))
                target_cap = clamp(1.0 - excess / 260.0, 0.50, 1.0)
                systems.set_reactor_cap(target_cap)
                systems.set_bus_split({"drive": 0.15 if systems.thermal_trip else 0.34, "rcs": 0.12, "coolant": 0.60 if systems.thermal_trip else 0.40, "sensors": 0.08, "pd": 0.05})
                note_once("purge_trim", "INFO", "eng_standby",
                          f"STANDBY: COOL_PURGE & reactor {target_cap * 100:.0f}% @ {systems.drive_temp_k:.0f}K")
            elif not systems.thermal_trip and systems.drive_temp_k < systems.t_warn_k - 140.0:
                if systems.radiator_mode != "BALANCED" or systems.reactor_cap < 0.99:
                    systems.set_radiator_mode("BALANCED")
                    systems.set_reactor_cap(1.0)
                    note_once("nominal_restore", "INFO", "eng_standby", "STANDBY: balanced cooling restored")

        elif self.policy == "COMBAT_POWER":
            if not systems.radiator_deployed:
                systems.set_radiator_deploy(True)
            need_pd = systems.pd_capacitor_mj < systems.pd_capacitor_max_mj - 0.5 or policy_mode in ("DEFEND_POINT", "ENGAGE_AUTHORIZED")
            target_split = (
                {"drive": 0.44, "rcs": 0.12, "coolant": 0.10, "sensors": 0.12, "pd": 0.22}
                if need_pd
                else {"drive": 0.54, "rcs": 0.14, "coolant": 0.12, "sensors": 0.12, "pd": 0.08}
            )
            key = "pd_charge" if need_pd else "combat_bal"
            if key != self._last_state_key:
                systems.set_bus_split(target_split)
                note_once(key, "INFO", "eng_standby",
                          "STANDBY: COMBAT_POWER boosting PD/Sensors bus" if need_pd else "STANDBY: COMBAT_POWER nominal split")

        elif self.policy == "SILENT_SOAK":
            if systems.heatsink_temp_k >= systems.heatsink_max_k * 0.97:
                systems.set_radiator_deploy(True)
                note_once("soak_emerg_vent", "WARNING", "standby_emergency_vent",
                          "STANDBY EMERGENCY VENT: heatsink critical — radiators deployed!")
            else:
                if systems.radiator_deployed and not self._soak_warned:
                    systems.set_radiator_deploy(False)
                if systems.reactor_cap > 0.35:
                    systems.set_reactor_cap(0.35)
                if systems.heatsink_temp_k >= systems.heatsink_max_k * 0.85 and not self._soak_warned:
                    self._soak_warned = True
                    note_once("soak_85", "WARNING", "heat_soak_warning",
                              "STANDBY SILENT_SOAK 85%: vent or deploy radiators soon")
                elif self._last_state_key is None:
                    note_once("soak_active", "INFO", "eng_standby", "STANDBY: SILENT_SOAK (radiators retracted, 35% cap)")

        elif self.policy == "SAFE_LIMP":
            systems.set_radiator_mode("DRIVE_PRIORITY")
            active_banks = [b for b in systems.banks.values() if b.active()]
            if len(active_banks) > 1 and systems.drive_temp_k >= systems.t_warn_k - 50.0:
                for bid, b in systems.banks.items():
                    if b.active() and b.heat_multiplier > 1.05:
                        systems.set_bank_state(bid, "isolate")
                        note_once(f"iso_{bid}", "WARNING", "eng_standby",
                                  f"STANDBY SAFE_LIMP: isolated hot degraded bank {bid.upper()}")
                        break
            elif self._last_state_key is None:
                note_once("limp_ready", "INFO", "eng_standby", "STANDBY: SAFE_LIMP guarding degraded bank")

        return events

    def snapshot_dict(self):
        return {
            "eng_policy": self.policy,
            "eng_policy_note": self.last_note,
        }
