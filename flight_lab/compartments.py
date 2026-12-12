"""Internal compartment graph, vacuum decompression, fire, and DC modeling."""

from __future__ import annotations

from dataclasses import dataclass, field


COMPARTMENT_IDS: tuple[str, ...] = (
    "bridge",
    "ops_deck",
    "magazine",
    "engineering",
    "drive_bay",
    "cargo_bay",
)

COMPARTMENT_LABELS: dict[str, str] = {
    "bridge": "Bridge",
    "ops_deck": "Ops Deck",
    "magazine": "Magazine",
    "engineering": "Engineering",
    "drive_bay": "Drive Bay",
    "cargo_bay": "Cargo Bay",
}

COMPARTMENT_VOLUMES_M3: dict[str, float] = {
    "bridge": 45.0,
    "ops_deck": 65.0,
    "magazine": 55.0,
    "engineering": 90.0,
    "drive_bay": 75.0,
    "cargo_bay": 110.0,
}

COMPARTMENT_DEFAULT_CREW: dict[str, int] = {
    "bridge": 1,
    "ops_deck": 2,
    "magazine": 1,
    "engineering": 2,
    "drive_bay": 0,
    "cargo_bay": 1,
}

ADJACENCY: dict[str, tuple[str, ...]] = {
    "bridge": ("ops_deck",),
    "ops_deck": ("bridge", "magazine", "cargo_bay"),
    "magazine": ("ops_deck", "engineering"),
    "cargo_bay": ("ops_deck", "engineering"),
    "engineering": ("magazine", "cargo_bay", "drive_bay"),
    "drive_bay": ("engineering",),
}
_ADJACENCY_PAIRS: tuple[tuple[str, str], ...] = tuple(
    (s, d) for s in COMPARTMENT_IDS for d in ADJACENCY.get(s, ()) if s < d
)

SUBSYSTEM_TO_COMPARTMENT: dict[str, str] = {
    "sensors": "bridge",
    "pd_turret": "ops_deck",
    "rcs_quad": "cargo_bay",
    "reactor": "engineering",
    "radiators": "engineering",
    "drive_a": "drive_bay",
    "drive_b": "drive_bay",
}

STD_PRESSURE_KPA = 101.3
VACUUM_THRESHOLD_KPA = 15.0
STD_TEMP_K = 295.0
VACUUM_CHILL_K = 265.0


def _clamp(value: float, lo: float, hi: float) -> float:
    v = float(value)
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


@dataclass
class Compartment:
    comp_id: str
    label: str
    volume_m3: float
    pressure_kpa: float = STD_PRESSURE_KPA
    o2_pct: float = 21.0
    temp_k: float = STD_TEMP_K
    fire_level: float = 0.0
    breach_rate: float = 0.0
    coolant_leak: float = 0.0
    hatch_sealed: bool = False
    vent_open: bool = False
    pressurizing: bool = False
    dc_team: bool = False
    crew_count: int = 0

    def is_vacuum(self) -> bool:
        return self.pressure_kpa <= VACUUM_THRESHOLD_KPA

    def state_tag(self) -> str:
        if self.fire_level > 0.05:
            return "FIRE"
        if self.breach_rate > 0.05:
            return "BREACH"
        if self.is_vacuum():
            return "VAC"
        if self.pressurizing:
            return "PRESS"
        return "NOMINAL"

    def snapshot_dict(self) -> dict[str, object]:
        return {
            "id": self.comp_id,
            "label": self.label,
            "volume_m3": round(float(self.volume_m3), 1),
            "pressure_kpa": round(float(self.pressure_kpa), 1),
            "o2_pct": round(float(self.o2_pct), 1),
            "temp_k": round(float(self.temp_k), 1),
            "fire_level": round(float(self.fire_level), 3),
            "breach_rate": round(float(self.breach_rate), 3),
            "coolant_leak": round(float(self.coolant_leak), 3),
            "hatch_sealed": bool(self.hatch_sealed),
            "vent_open": bool(self.vent_open),
            "pressurizing": bool(self.pressurizing),
            "dc_team": bool(self.dc_team),
            "vacuum": bool(self.is_vacuum()),
            "crew_count": int(self.crew_count),
            "state": self.state_tag(),
            "neighbors": list(ADJACENCY.get(self.comp_id, ())),
        }

    def export_state(self) -> dict[str, object]:
        return {
            "comp_id": self.comp_id,
            "pressure_kpa": float(self.pressure_kpa),
            "o2_pct": float(self.o2_pct),
            "temp_k": float(self.temp_k),
            "fire_level": float(self.fire_level),
            "breach_rate": float(self.breach_rate),
            "coolant_leak": float(self.coolant_leak),
            "hatch_sealed": bool(self.hatch_sealed),
            "vent_open": bool(self.vent_open),
            "pressurizing": bool(self.pressurizing),
            "dc_team": bool(self.dc_team),
            "crew_count": int(self.crew_count),
        }

    def restore_state(self, state: dict[str, object]) -> None:
        self.pressure_kpa = _clamp(float(state.get("pressure_kpa", STD_PRESSURE_KPA)), 0.0, STD_PRESSURE_KPA)
        self.o2_pct = _clamp(float(state.get("o2_pct", 21.0)), 0.0, 21.0)
        self.temp_k = _clamp(float(state.get("temp_k", STD_TEMP_K)), 180.0, 750.0)
        self.fire_level = _clamp(float(state.get("fire_level", 0.0)), 0.0, 1.0)
        self.breach_rate = _clamp(float(state.get("breach_rate", 0.0)), 0.0, 1.0)
        self.coolant_leak = _clamp(float(state.get("coolant_leak", 0.0)), 0.0, 1.0)
        self.hatch_sealed = bool(state.get("hatch_sealed", False))
        self.vent_open = bool(state.get("vent_open", False))
        self.pressurizing = bool(state.get("pressurizing", False))
        self.dc_team = bool(state.get("dc_team", False))
        self.crew_count = max(0, int(state.get("crew_count", self.crew_count)))


def default_compartments() -> dict[str, Compartment]:
    return {
        comp_id: Compartment(
            comp_id=comp_id,
            label=COMPARTMENT_LABELS[comp_id],
            volume_m3=COMPARTMENT_VOLUMES_M3[comp_id],
            crew_count=COMPARTMENT_DEFAULT_CREW[comp_id],
        )
        for comp_id in COMPARTMENT_IDS
    }


@dataclass
class CompartmentGraph:
    compartments: dict[str, Compartment] = field(default_factory=default_compartments)
    last_dc_deck: str = ""

    def get(self, comp_id: str) -> Compartment | None:
        return self.compartments.get(str(comp_id).strip().lower())

    def _resolve_targets(self, target: str) -> list[Compartment]:
        key = str(target).strip().lower()
        if key in ("all", "*", "combat_vac", "ship"):
            return [self.compartments[cid] for cid in COMPARTMENT_IDS]
        comp = self.compartments.get(key)
        return [comp] if comp is not None else []

    def set_vent(self, target: str, vent: bool) -> tuple[bool, str, list[str]]:
        comps = self._resolve_targets(target)
        if not comps:
            return False, f"unknown_compartment:{target}", []
        changed: list[str] = []
        for comp in comps:
            if vent:
                comp.vent_open = True
                comp.pressurizing = False
            else:
                comp.vent_open = False
                comp.pressurizing = True
            changed.append(comp.comp_id)
        return True, ("vent_open" if vent else "pressurize"), changed

    def set_hatch(self, target: str, sealed: bool) -> tuple[bool, str, list[str]]:
        comps = self._resolve_targets(target)
        if not comps:
            return False, f"unknown_compartment:{target}", []
        changed: list[str] = []
        for comp in comps:
            comp.hatch_sealed = bool(sealed)
            changed.append(comp.comp_id)
        return True, ("hatch_sealed" if sealed else "hatch_open"), changed

    def send_dc(self, target: str) -> tuple[bool, str]:
        key = str(target).strip().lower()
        if key in ("none", "standdown", "recall", ""):
            for comp in self.compartments.values():
                comp.dc_team = False
            self.last_dc_deck = ""
            return True, "dc_recalled"
        comp = self.compartments.get(key)
        if comp is None:
            return False, f"unknown_compartment:{target}"
        for item in self.compartments.values():
            item.dc_team = item.comp_id == key
        self.last_dc_deck = key
        return True, f"dc_assigned:{key}"

    def apply_penetration(
        self,
        hit_key: str,
        damage: float,
        tick: int = 0,
    ) -> dict[str, object]:
        deck_id = SUBSYSTEM_TO_COMPARTMENT.get(str(hit_key).strip().lower(), "cargo_bay")
        comp = self.compartments[deck_id]
        dmg = max(0.0, float(damage))
        pressurized = not comp.is_vacuum()
        if pressurized:
            spall_bonus = 0.22
            fire_added = _clamp(0.45 + 0.10 * min(dmg, 1.5), 0.0, 0.85)
            breach_added = _clamp(0.38 + 0.12 * min(dmg, 1.5), 0.0, 0.85)
            comp.fire_level = _clamp(comp.fire_level + fire_added, 0.0, 1.0)
            comp.breach_rate = _clamp(comp.breach_rate + breach_added, 0.0, 1.0)
            if hit_key in ("reactor", "radiators", "drive_a", "drive_b"):
                comp.coolant_leak = _clamp(comp.coolant_leak + 0.20, 0.0, 1.0)
        else:
            spall_bonus = 0.0
            fire_added = 0.0
            breach_added = _clamp(0.25 + 0.08 * min(dmg, 1.5), 0.0, 0.65)
            comp.breach_rate = _clamp(comp.breach_rate + breach_added, 0.0, 1.0)
        return {
            "tick": int(tick),
            "deck": deck_id,
            "label": comp.label,
            "pressurized": pressurized,
            "spall_bonus": spall_bonus,
            "fire_added": round(fire_added, 3),
            "breach_added": round(breach_added, 3),
        }

    def engineering_vacuum_penalty(self) -> float:
        eng = self.compartments["engineering"]
        return 0.70 if eng.is_vacuum() else 1.0

    def active_dc_deck(self) -> str:
        for cid in COMPARTMENT_IDS:
            if self.compartments[cid].dc_team:
                return cid
        return ""

    def step(
        self,
        dt: float,
        subsystems=None,
        systems=None,
    ) -> dict[str, object]:
        step_dt = max(0.0, float(dt))
        if step_dt <= 0.0:
            return self.summary_metrics()

        # 1. Equalize pressure between adjacent unsealed compartments conserving P*V.
        eq_rate = _clamp(1.8 * step_dt, 0.0, 0.40)
        comps = self.compartments
        for src_id, dst_id in _ADJACENCY_PAIRS:
            src = comps[src_id]
            dst = comps[dst_id]
            if src.hatch_sealed or dst.hatch_sealed or src.pressure_kpa == dst.pressure_kpa:
                continue
            total_vol = src.volume_m3 + dst.volume_m3
            if total_vol < 1.0:
                total_vol = 1.0
            eq_p = (src.pressure_kpa * src.volume_m3 + dst.pressure_kpa * dst.volume_m3) / total_vol
            src.pressure_kpa = _clamp(src.pressure_kpa + (eq_p - src.pressure_kpa) * eq_rate, 0.0, STD_PRESSURE_KPA)
            dst.pressure_kpa = _clamp(dst.pressure_kpa + (eq_p - dst.pressure_kpa) * eq_rate, 0.0, STD_PRESSURE_KPA)

        # 2. Per-compartment vent, breach bleed, pressurization, fire, thermal, DC repairs.
        for cid in COMPARTMENT_IDS:
            comp = self.compartments[cid]
            if comp.vent_open:
                comp.pressure_kpa = _clamp(comp.pressure_kpa - 45.0 * step_dt, 0.0, STD_PRESSURE_KPA)
            if comp.breach_rate > 0.0:
                comp.pressure_kpa = _clamp(comp.pressure_kpa - comp.breach_rate * 28.0 * step_dt, 0.0, STD_PRESSURE_KPA)
            if comp.pressurizing and not comp.vent_open:
                net_fill = max(4.0, 32.0 - comp.breach_rate * 26.0)
                comp.pressure_kpa = _clamp(comp.pressure_kpa + net_fill * step_dt, 0.0, STD_PRESSURE_KPA)
                if comp.pressure_kpa >= STD_PRESSURE_KPA - 0.05 and comp.breach_rate <= 0.02:
                    comp.pressure_kpa = STD_PRESSURE_KPA
                    comp.pressurizing = False

            if comp.pressure_kpa < VACUUM_THRESHOLD_KPA:
                # Oxygen-starved vacuum extinguishes fires rapidly.
                comp.fire_level = _clamp(comp.fire_level - 0.65 * step_dt, 0.0, 1.0)
            elif comp.fire_level > 0.0:
                # Burn feeds gently while oxygen remains.
                comp.fire_level = _clamp(comp.fire_level + 0.025 * step_dt, 0.0, 1.0)

            comp.o2_pct = _clamp(
                21.0 * (comp.pressure_kpa / STD_PRESSURE_KPA) * (1.0 - 0.30 * comp.fire_level),
                0.0,
                21.0,
            )

            if comp.dc_team:
                eff = 0.60 if comp.is_vacuum() else 1.0
                comp.fire_level = _clamp(comp.fire_level - 0.16 * eff * step_dt, 0.0, 1.0)
                comp.breach_rate = _clamp(comp.breach_rate - 0.12 * eff * step_dt, 0.0, 1.0)
                comp.coolant_leak = _clamp(comp.coolant_leak - 0.14 * eff * step_dt, 0.0, 1.0)

            if comp.fire_level > 0.02:
                comp.temp_k = _clamp(comp.temp_k + 12.0 * comp.fire_level * step_dt, VACUUM_CHILL_K, 620.0)
            else:
                target_t = VACUUM_CHILL_K if comp.is_vacuum() else STD_TEMP_K
                comp.temp_k = _clamp(comp.temp_k + (target_t - comp.temp_k) * min(1.0, 0.35 * step_dt), VACUUM_CHILL_K, 620.0)

            if comp.coolant_leak > 0.02:
                comp.temp_k = _clamp(comp.temp_k + 4.5 * comp.coolant_leak * step_dt, VACUUM_CHILL_K, 620.0)

            # Secondary subsystem wear from unattended fire.
            if subsystems is not None and comp.fire_level > 0.20:
                for sub_key, mapped_deck in SUBSYSTEM_TO_COMPARTMENT.items():
                    if mapped_deck == cid:
                        node = subsystems.nodes.get(sub_key)
                        if node is not None and node.health > 0.05:
                            node.health = _clamp(node.health - 0.008 * comp.fire_level * step_dt, 0.05, 1.0)

        if systems is not None:
            # Coolant leak or deck fires add slight thermal waste load.
            leak_sum = sum(c.coolant_leak for c in self.compartments.values())
            fire_sum = sum(c.fire_level for c in self.compartments.values())
            if (leak_sum > 0.01 or fire_sum > 0.01) and hasattr(systems, "thermal_load"):
                systems.thermal_load = _clamp(
                    float(systems.thermal_load) + (0.018 * fire_sum + 0.012 * leak_sum) * step_dt,
                    0.0,
                    1.0,
                )

        return self.summary_metrics()

    def repair_all(self) -> None:
        for comp in self.compartments.values():
            comp.fire_level = 0.0
            comp.breach_rate = 0.0
            comp.coolant_leak = 0.0
            comp.temp_k = STD_TEMP_K
            comp.dc_team = False
            comp.vent_open = False
            comp.pressurizing = False
            comp.pressure_kpa = STD_PRESSURE_KPA
            comp.o2_pct = 21.0
        self.last_dc_deck = ""

    def summary_metrics(self) -> dict[str, object]:
        vacuum_decks = [cid for cid in COMPARTMENT_IDS if self.compartments[cid].is_vacuum()]
        fire_decks = [cid for cid in COMPARTMENT_IDS if self.compartments[cid].fire_level > 0.05]
        breach_decks = [cid for cid in COMPARTMENT_IDS if self.compartments[cid].breach_rate > 0.05]
        sealed_decks = [cid for cid in COMPARTMENT_IDS if self.compartments[cid].hatch_sealed]
        dc_deck = self.active_dc_deck()
        mean_p = sum(self.compartments[cid].pressure_kpa for cid in COMPARTMENT_IDS) / float(len(COMPARTMENT_IDS))
        if fire_decks:
            atmo_status = "FIRE"
        elif breach_decks:
            atmo_status = "BREACH"
        elif len(vacuum_decks) == len(COMPARTMENT_IDS):
            atmo_status = "VACUUM"
        elif vacuum_decks:
            atmo_status = "PARTIAL VAC"
        else:
            atmo_status = "PRESSURIZED"
        return {
            "atmo_status": atmo_status,
            "mean_pressure_kpa": round(mean_p, 1),
            "vacuum_count": len(vacuum_decks),
            "fire_count": len(fire_decks),
            "breach_count": len(breach_decks),
            "sealed_count": len(sealed_decks),
            "vacuum_decks": vacuum_decks,
            "fire_decks": fire_decks,
            "breach_decks": breach_decks,
            "sealed_decks": sealed_decks,
            "dc_deck": dc_deck,
            "eng_vac_penalty": self.engineering_vacuum_penalty(),
        }

    def snapshot_dict(self) -> dict[str, object]:
        summary = self.summary_metrics()
        summary["decks"] = [self.compartments[cid].snapshot_dict() for cid in COMPARTMENT_IDS]
        return summary

    def export_state(self) -> dict[str, object]:
        return {
            "last_dc_deck": self.last_dc_deck,
            "decks": {cid: self.compartments[cid].export_state() for cid in COMPARTMENT_IDS},
        }

    def restore_state(self, state: dict[str, object]) -> None:
        self.last_dc_deck = str(state.get("last_dc_deck", ""))
        decks = state.get("decks", {})
        if isinstance(decks, dict):
            for cid in COMPARTMENT_IDS:
                raw = decks.get(cid)
                if isinstance(raw, dict):
                    self.compartments[cid].restore_state(raw)
