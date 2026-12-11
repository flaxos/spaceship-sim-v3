"""Parameterized combat, stealth & economy balance telemetry benchmark across all 6 hulls & 3 difficulties."""
from __future__ import annotations

import json

from flight_lab.balance import DIFFICULTY_PRESETS, HULL_BALANCE_TARGETS, VALID_DIFFICULTIES
from flight_lab.simulation import Simulation


def _hits_to_kill_contact(difficulty: str) -> int:
    sim = Simulation("encounter_01", difficulty=difficulty, epoch=f"b_out_{difficulty}")
    target = sim._find_contact("corsair_01")
    events = []
    hits = 0
    while not target["subsystems"].mission_kill() and hits < 20:
        hits += 1
        sim._apply_contact_hit(target, sim.primary_ship, 0.65, targeted=True, preferred_subsystem="drive_a", events=events)
        if target["subsystems"].node("drive_a").status == "DESTROYED":
            sim._apply_contact_hit(target, sim.primary_ship, 0.65, targeted=True, preferred_subsystem="drive_b", events=events)
            hits += 1
    return hits


def _hits_to_kill_player(hull_id: str, difficulty: str) -> int:
    sim = Simulation("sector_01", hull_id=hull_id, difficulty=difficulty, epoch=f"b_in_{hull_id}_{difficulty}")
    ship = sim.primary_ship
    scale = float(sim.balance["incoming_damage_scale"])
    events = []
    hits = 0
    while not ship.subsystems.mission_kill() and hits < 20:
        hits += 1
        ship.apply_incoming_hit(hits, 0.45 * scale, targeted=False, label="Benchmark Salvo", events=events)
    return hits


def _hull_stealth_profile(hull_id: str) -> dict:
    sim = Simulation("sector_01", hull_id=hull_id, epoch=f"stealth_{hull_id}")
    ship = sim.primary_ship
    open_kw = ship.systems.ir_signature_kw(0.0)
    open_range = ship.sensors.own_ir_detect_range_m(ship.systems, 0.0)
    ship.systems.set_radiator_deploy(False)
    dark_kw = ship.systems.ir_signature_kw(0.0)
    dark_range = ship.sensors.own_ir_detect_range_m(ship.systems, 0.0)
    ship.sensors.ping_active_ticks = 10
    ping_range = ship.sensors.own_ir_detect_range_m(ship.systems, 0.0)
    ship.sensors.ping_active_ticks = 0
    ship.systems.set_radiator_deploy(True)
    torch_kw = ship.systems.ir_signature_kw(1.0)
    torch_range = ship.sensors.own_ir_detect_range_m(ship.systems, 1.0)
    return {
        "hull_id": hull_id,
        "role": HULL_BALANCE_TARGETS[hull_id]["role"],
        "open_ir_kw": round(open_kw, 2),
        "open_detect_m": round(open_range, 1),
        "dark_ir_kw": round(dark_kw, 2),
        "dark_detect_m": round(dark_range, 1),
        "torch_ir_kw": round(torch_kw, 2),
        "torch_detect_m": round(torch_range, 1),
        "ping_detect_m": round(ping_range, 1),
        "target_dark_ceil_m": HULL_BALANCE_TARGETS[hull_id]["dark_ir_max_m"],
    }


def _sandbox_payouts(difficulty: str) -> dict:
    sim = Simulation("sector_sandbox_v2", seed=330, difficulty=difficulty, epoch=f"sb_{difficulty}")
    contracts = sim.snapshot()["contracts"]
    by_kind = {c["kind"]: int(c["reward_credits"]) for c in contracts.values()}
    return by_kind


def run_benchmark() -> dict:
    hulls = {}
    for hid in HULL_BALANCE_TARGETS:
        stealth = _hull_stealth_profile(hid)
        stealth["hits_to_kill_player"] = {d: _hits_to_kill_player(hid, d) for d in VALID_DIFFICULTIES}
        hulls[hid] = stealth

    difficulties = {}
    for diff in VALID_DIFFICULTIES:
        difficulties[diff] = {
            "preset": DIFFICULTY_PRESETS[diff],
            "hits_to_kill_corsair": _hits_to_kill_contact(diff),
            "sandbox_payouts": _sandbox_payouts(diff),
        }
    return {"hulls": hulls, "difficulties": difficulties}


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
