"""CS-08 Proving Grounds Monte Carlo Combat Simulator & Catmull-Rom Replay Director Math (ADR-103).

Runs deterministic N-seed headless 60 Hz ship-vs-ship (`1v1`) or squadron-vs-squadron (`2v2`)
duels pitting any stock or Creation Suite (`CS-01`/`CS-05`/`CS-07`) ships, loadouts, and AI
Watch-Officer doctrines against each other. Outputs win-rate %, median/p95 Time-to-Kill (TTK),
railgun hit %, PDC torpedo-intercept %, peak heatsink `K`, thermal trip rate, propellant consumed,
flip-and-burn margin, and a saved `.jsonl` replay (+ `.cam.json` Catmull-Rom camera spline) of
the median/closest match for instant 3D inspection in `ReplayTheatre`.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import copy
import json
import math
import multiprocessing
import os
from pathlib import Path
import statistics
import threading
import time
from typing import Any

from ..balance import VALID_DIFFICULTIES
from ..hulls import apply_loadout_to_hull, is_valid_hull, is_valid_loadout, load_hull
from ..motion import dot, norm, sub
from ..simulation import Simulation
from ..watch_officer import VALID_WATCH_DOCTRINES
from .registry import get_content_registry, resolve_content_dir
from .weapons_schema import validate_identifier

VALID_DUEL_MODES = ("1v1", "2v2")
HZ = 60.0

PROVING_PRESETS: dict[str, dict[str, Any]] = {
    "corvette_mirror_1v1": {
        "preset_id": "corvette_mirror_1v1",
        "title": "Meridian Corvette 1v1 Mirror Duel (3.8 km)",
        "mode": "1v1",
        "alpha_hull_id": "corvette_escort",
        "alpha_wing_hull_id": "morrigan_patrol",
        "alpha_loadout_id": "standard",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "corvette_escort",
        "beta_wing_hull_id": "morrigan_patrol",
        "beta_loadout_id": "standard",
        "beta_doctrine": "AGGRESSIVE",
        "range_m": 3800.0,
        "closing_speed_mps": 24.0,
        "seeds": 8,
        "seed_start": 101,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_corvette_mirror_01",
    },
    "bastion_vs_corvette_1v1": {
        "preset_id": "bastion_vs_corvette_1v1",
        "title": "Bastion Heavy Gunship vs Meridian Corvette (4.4 km)",
        "mode": "1v1",
        "alpha_hull_id": "bastion_gunship",
        "alpha_wing_hull_id": "corvette_escort",
        "alpha_loadout_id": "gimbal_rail",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "corvette_escort",
        "beta_wing_hull_id": "morrigan_patrol",
        "beta_loadout_id": "torp_salvo_rack",
        "beta_doctrine": "AGGRESSIVE",
        "range_m": 4400.0,
        "closing_speed_mps": 20.0,
        "seeds": 8,
        "seed_start": 201,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_bastion_vs_corvette_01",
    },
    "stealth_ambush_1v1": {
        "preset_id": "stealth_ambush_1v1",
        "title": "Kestrel EW Recon vs Vanguard Patrol Interceptor (3.2 km)",
        "mode": "1v1",
        "alpha_hull_id": "kestrel_recon",
        "alpha_wing_hull_id": "kestrel_recon",
        "alpha_loadout_id": "jammer_pod",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "morrigan_patrol",
        "beta_wing_hull_id": "morrigan_patrol",
        "beta_loadout_id": "standard",
        "beta_doctrine": "CONSERVATIVE",
        "range_m": 3200.0,
        "closing_speed_mps": 28.0,
        "seeds": 8,
        "seed_start": 301,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_stealth_ambush_01",
    },
    "squadron_2v2_brawl": {
        "preset_id": "squadron_2v2_brawl",
        "title": "2v2 Belt Taskforce Skirmish (Corvette + Patrol vs Gunship + Recon)",
        "mode": "2v2",
        "alpha_hull_id": "corvette_escort",
        "alpha_wing_hull_id": "morrigan_patrol",
        "alpha_loadout_id": "standard",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "bastion_gunship",
        "beta_wing_hull_id": "kestrel_recon",
        "beta_loadout_id": "standard",
        "beta_doctrine": "AGGRESSIVE",
        "range_m": 4600.0,
        "closing_speed_mps": 22.0,
        "seeds": 8,
        "seed_start": 401,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_squadron_2v2_01",
    },
    "umbra_stealth_ambush_1v1": {
        "preset_id": "umbra_stealth_ambush_1v1",
        "title": "Umbra Black-Hull Stealth Frigate vs Morrigan Patrol (3.4 km)",
        "mode": "1v1",
        "alpha_hull_id": "umbra_stealth",
        "alpha_wing_hull_id": "umbra_stealth",
        "alpha_loadout_id": "cryo_stealth_baffles",
        "alpha_doctrine": "STEALTH",
        "beta_hull_id": "morrigan_patrol",
        "beta_wing_hull_id": "morrigan_patrol",
        "beta_loadout_id": "standard",
        "beta_doctrine": "CONSERVATIVE",
        "range_m": 3400.0,
        "closing_speed_mps": 24.0,
        "seeds": 6,
        "seed_start": 501,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_umbra_stealth_01",
    },
    "halberd_destroyer_duel_1v1": {
        "preset_id": "halberd_destroyer_duel_1v1",
        "title": "Halberd Railgun Destroyer vs Bastion Gunship (5.2 km)",
        "mode": "1v1",
        "alpha_hull_id": "halberd_destroyer",
        "alpha_wing_hull_id": "corvette_escort",
        "alpha_loadout_id": "standard",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "bastion_gunship",
        "beta_wing_hull_id": "corvette_escort",
        "beta_loadout_id": "gimbal_rail",
        "beta_doctrine": "AGGRESSIVE",
        "range_m": 5200.0,
        "closing_speed_mps": 18.0,
        "seeds": 6,
        "seed_start": 601,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_halberd_destroyer_01",
    },
    "aegis_cruiser_flagship_2v2": {
        "preset_id": "aegis_cruiser_flagship_2v2",
        "title": "Aegis Cruiser + Corvette vs Halberd Destroyer + Umbra Stealth (5.8 km)",
        "mode": "2v2",
        "alpha_hull_id": "aegis_cruiser",
        "alpha_wing_hull_id": "corvette_escort",
        "alpha_loadout_id": "standard",
        "alpha_doctrine": "AGGRESSIVE",
        "beta_hull_id": "halberd_destroyer",
        "beta_wing_hull_id": "umbra_stealth",
        "beta_loadout_id": "standard",
        "beta_doctrine": "AGGRESSIVE",
        "range_m": 5800.0,
        "closing_speed_mps": 20.0,
        "seeds": 6,
        "seed_start": 701,
        "max_ticks": 2400,
        "difficulty": "spacer",
        "attribute_pack_id": "",
        "save_replay": True,
        "replay_id": "proving_aegis_flagship_2v2_01",
    },
}


def _finite(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _bound(val: Any, lo: float, hi: float, label: str) -> float:
    if not _finite(val):
        raise ValueError(f"non_finite_{label}")
    f = float(val)
    if f < lo or f > hi:
        raise ValueError(f"out_of_bounds_{label}:{f}_not_in_[{lo},{hi}]")
    return f


def evaluate_proving_config(cfg: dict[str, Any], *, content_dir: str | Path | None = None) -> dict[str, Any]:
    """Validate & normalize a Proving Grounds Monte Carlo duel configuration."""
    if not isinstance(cfg, dict):
        raise ValueError("proving_config_must_be_object")

    cdir = resolve_content_dir(content_dir)
    prev_env = os.environ.get("SSV3_CONTENT_DIR")
    os.environ["SSV3_CONTENT_DIR"] = str(cdir)
    try:
        reg = get_content_registry(cdir)
        mode = str(cfg.get("mode") or "1v1").strip().lower()
        if mode not in VALID_DUEL_MODES:
            raise ValueError(f"invalid_duel_mode:{mode}")

        alpha_hull = str(cfg.get("alpha_hull_id") or "corvette_escort").strip().lower()
        beta_hull = str(cfg.get("beta_hull_id") or "corvette_escort").strip().lower()
        if not is_valid_hull(alpha_hull):
            raise ValueError(f"unknown_alpha_hull_id:{alpha_hull}")
        if not is_valid_hull(beta_hull):
            raise ValueError(f"unknown_beta_hull_id:{beta_hull}")

        alpha_wing = str(cfg.get("alpha_wing_hull_id") or alpha_hull).strip().lower()
        beta_wing = str(cfg.get("beta_wing_hull_id") or beta_hull).strip().lower()
        if mode == "2v2":
            if not is_valid_hull(alpha_wing):
                raise ValueError(f"unknown_alpha_wing_hull_id:{alpha_wing}")
            if not is_valid_hull(beta_wing):
                raise ValueError(f"unknown_beta_wing_hull_id:{beta_wing}")

        alpha_loadout = str(cfg.get("alpha_loadout_id") or "standard").strip().lower()
        beta_loadout = str(cfg.get("beta_loadout_id") or "standard").strip().lower()
        if not is_valid_loadout(alpha_loadout):
            raise ValueError(f"unknown_alpha_loadout_id:{alpha_loadout}")
        if not is_valid_loadout(beta_loadout):
            raise ValueError(f"unknown_beta_loadout_id:{beta_loadout}")

        # Verify hull-loadout hardpoint compatibility upfront (e.g. gimbal_rail requires >=2 railguns)
        apply_loadout_to_hull(load_hull(alpha_hull), alpha_loadout)
        apply_loadout_to_hull(load_hull(beta_hull), beta_loadout)

        alpha_doc = str(cfg.get("alpha_doctrine") or "AGGRESSIVE").strip().upper()
        beta_doc = str(cfg.get("beta_doctrine") or "AGGRESSIVE").strip().upper()
        if alpha_doc not in VALID_WATCH_DOCTRINES:
            raise ValueError(f"invalid_alpha_doctrine:{alpha_doc}")
        if beta_doc not in VALID_WATCH_DOCTRINES:
            raise ValueError(f"invalid_beta_doctrine:{beta_doc}")

        range_m = round(_bound(cfg.get("range_m", 3800.0), 800.0, 25000.0, "range_m"), 1)
        closing_mps = round(_bound(cfg.get("closing_speed_mps", 22.0), 0.0, 120.0, "closing_speed_mps"), 2)
        seeds = int(_bound(cfg.get("seeds", 8), 1, 32, "seeds"))
        seed_start = int(_bound(cfg.get("seed_start", 101), 1, 999999, "seed_start"))
        max_ticks = int(_bound(cfg.get("max_ticks", 2400), 300, 7200, "max_ticks"))

        diff = str(cfg.get("difficulty") or "spacer").strip().lower()
        if diff not in VALID_DIFFICULTIES:
            raise ValueError(f"invalid_difficulty:{diff}")

        attr_pack_id = str(cfg.get("attribute_pack_id") or "").strip().lower()
        if attr_pack_id and attr_pack_id != "stock_canonical":
            if not reg.has_attribute_pack(attr_pack_id):
                raise ValueError(f"unknown_attribute_pack_id:{attr_pack_id}")

        save_replay = bool(cfg.get("save_replay", True))
        raw_rep_id = str(cfg.get("replay_id") or f"proving_{alpha_hull}_vs_{beta_hull}").strip().lower()
        replay_id = validate_identifier(raw_rep_id[:48], "replay_id") if save_replay else ""

        return {
            "mode": mode,
            "alpha_hull_id": alpha_hull,
            "alpha_wing_hull_id": alpha_wing,
            "alpha_loadout_id": alpha_loadout,
            "alpha_doctrine": alpha_doc,
            "beta_hull_id": beta_hull,
            "beta_wing_hull_id": beta_wing,
            "beta_loadout_id": beta_loadout,
            "beta_doctrine": beta_doc,
            "range_m": range_m,
            "closing_speed_mps": closing_mps,
            "seeds": seeds,
            "seed_start": seed_start,
            "max_ticks": max_ticks,
            "difficulty": diff,
            "attribute_pack_id": "" if attr_pack_id == "stock_canonical" else attr_pack_id,
            "save_replay": save_replay,
            "replay_id": replay_id,
        }
    finally:
        if prev_env is None:
            os.environ.pop("SSV3_CONTENT_DIR", None)
        else:
            os.environ["SSV3_CONTENT_DIR"] = prev_env


def _safe_wing_loadout(hull_id: str, preferred_loadout: str) -> str:
    try:
        apply_loadout_to_hull(load_hull(hull_id), preferred_loadout)
        return preferred_loadout
    except Exception:
        return "standard"


def _build_duel_manifest(resolved_cfg: dict[str, Any], seed: int) -> dict[str, Any]:
    rng_m = float(resolved_cfg["range_m"])
    half_v = float(resolved_cfg["closing_speed_mps"]) * 0.5
    ships: list[dict[str, Any]] = [
        {
            "id": "alpha_lead",
            "faction": "alpha",
            "hull_id": resolved_cfg["alpha_hull_id"],
            "loadout": resolved_cfg["alpha_loadout_id"],
            "physics_model": "expanse_v1",
            "position_m": [0.0, 0.0, 0.0],
            "velocity_mps": [half_v, 0.0, 0.0],
            "q": [1.0, 0.0, 0.0, 0.0],
        }
    ]
    if resolved_cfg["mode"] == "2v2":
        ships.append({
            "id": "alpha_wing",
            "faction": "alpha",
            "hull_id": resolved_cfg["alpha_wing_hull_id"],
            "loadout": _safe_wing_loadout(resolved_cfg["alpha_wing_hull_id"], resolved_cfg["alpha_loadout_id"]),
            "physics_model": "expanse_v1",
            "position_m": [-160.0, -340.0, 45.0],
            "velocity_mps": [half_v, 0.0, 0.0],
            "q": [1.0, 0.0, 0.0, 0.0],
        })

    ships.append({
        "id": "beta_lead",
        "faction": "beta",
        "hull_id": resolved_cfg["beta_hull_id"],
        "loadout": resolved_cfg["beta_loadout_id"],
        "physics_model": "expanse_v1",
        "position_m": [rng_m, 95.0, 0.0],
        "velocity_mps": [-half_v, 0.0, 0.0],
        "q": [0.0, 0.0, 0.0, 1.0],
    })
    if resolved_cfg["mode"] == "2v2":
        ships.append({
            "id": "beta_wing",
            "faction": "beta",
            "hull_id": resolved_cfg["beta_wing_hull_id"],
            "loadout": _safe_wing_loadout(resolved_cfg["beta_wing_hull_id"], resolved_cfg["beta_loadout_id"]),
            "physics_model": "expanse_v1",
            "position_m": [rng_m + 160.0, -280.0, -45.0],
            "velocity_mps": [-half_v, 0.0, 0.0],
            "q": [0.0, 0.0, 0.0, 1.0],
        })

    return {
        "scenario_id": "proving_grounds_arena",
        "title": f"Proving Grounds · {resolved_cfg['alpha_hull_id']} vs {resolved_cfg['beta_hull_id']}",
        "seed": int(seed),
        "enabled_seats": ["helm", "engineering", "ops", "command"],
        "ships": ships,
        "contacts": [
            {
                "id": "arena_nav_relay",
                "kind": "beacon",
                "position_m": [round(rng_m * 0.5, 1), 40.0, 0.0],
                "velocity_mps": [0.0, 0.0, 0.0],
                "emission": 1.4,
            }
        ],
        "objective": {"type": "fleet_skirmish"},
    }


def _ship_mean_health(ship: Any) -> float:
    nodes = list(ship.subsystems.nodes.values())
    if not nodes:
        return 1.0
    return sum(float(n.health) for n in nodes) / len(nodes)


def _simulate_seed_worker(args: tuple[dict[str, Any], int, str, bool]) -> dict[str, Any]:
    resolved_cfg, seed, content_dir_str, record_trace = args
    os.environ["SSV3_CONTENT_DIR"] = content_dir_str
    manifest = _build_duel_manifest(resolved_cfg, seed)
    sim = Simulation(
        manifest_data=manifest,
        seed=seed,
        epoch=f"proving_s{seed}",
        difficulty=resolved_cfg["difficulty"],
        attribute_pack=resolved_cfg["attribute_pack_id"] or None,
    )

    alpha_ships = [s for s in sim.ships.values() if s.faction == "alpha"]
    beta_ships = [s for s in sim.ships.values() if s.faction == "beta"]

    for s in alpha_ships:
        for seat in s.watch_officers.officers:
            s.watch_officers.configure(seat, True, resolved_cfg["alpha_doctrine"])
    for s in beta_ships:
        for seat in s.watch_officers.officers:
            s.watch_officers.configure(seat, True, resolved_cfg["beta_doctrine"])

    init_fuel = {
        "alpha": sum(float(s.systems.main_fuel_kg) for s in alpha_ships),
        "beta": sum(float(s.systems.main_fuel_kg) for s in beta_ships),
    }

    stats: dict[str, dict[str, Any]] = {
        "alpha": {
            "railgun_fired": 0,
            "railgun_hits": 0,
            "torpedoes_launched": 0,
            "incoming_salvos": 0,
            "pdc_intercepts": 0,
            "salvo_impacts_suffered": 0,
            "cm_spoofs": 0,
            "peak_drive_temp_k": 300.0,
            "peak_heatsink_temp_k": 300.0,
            "thermal_tripped": False,
        },
        "beta": {
            "railgun_fired": 0,
            "railgun_hits": 0,
            "torpedoes_launched": 0,
            "incoming_salvos": 0,
            "pdc_intercepts": 0,
            "salvo_impacts_suffered": 0,
            "cm_spoofs": 0,
            "peak_drive_temp_k": 300.0,
            "peak_heatsink_temp_k": 300.0,
            "thermal_tripped": False,
        },
    }

    ship_faction = {sid: s.faction for sid, s in sim.ships.items()}
    max_ticks = int(resolved_cfg["max_ticks"])
    sample_stride = max(1, max_ticks // 24)
    curve_ticks: list[int] = []
    curve_range: list[float] = []
    curve_alpha_heat: list[float] = []
    curve_beta_heat: list[float] = []

    min_range_m = float(resolved_cfg["range_m"])
    min_flip_margin_alpha = float(resolved_cfg["range_m"])
    min_flip_margin_beta = float(resolved_cfg["range_m"])
    trace_lines: list[str] = []

    a_lead = alpha_ships[0]
    b_lead = beta_ships[0]

    for step_idx in range(1, max_ticks + 1):
        acks, events = sim.step([], set())
        if record_trace:
            row = {
                "tick": sim.tick,
                "commands": [],
                "disconnected": [],
                "wall_expired": False,
                "wall_expired_ships": [],
                "backlog": 0,
                "rejected": [],
                "wire_acks": [],
                "acks": acks,
                "events": events,
                "snapshot": sim.snapshot(),
            }
            trace_lines.append(json.dumps(row, separators=(",", ":")))

        for ev in events:
            sid = str(ev.get("ship_id") or "")
            fac = ship_faction.get(sid)
            if fac not in ("alpha", "beta"):
                continue
            opp = "beta" if fac == "alpha" else "alpha"
            reason = str(ev.get("reason") or "")
            st = stats[fac]
            if reason == "railgun_fired":
                st["railgun_fired"] += 1
            elif reason == "target_subsystem_hit":
                # Subsystem hit emitted on the attacker or victim depending on weapon path; check extra
                st["railgun_hits"] += 1
            elif reason == "hull_impact":
                # Railgun kinetic slug impact on `fac` means `opp` scored a railgun hit!
                stats[opp]["railgun_hits"] += 1
            elif reason == "torpedo_launched":
                st["torpedoes_launched"] += 1
                stats[opp]["incoming_salvos"] += 1
            elif reason == "pd_intercept":
                st["pdc_intercepts"] += 1
            elif reason == "salvo_impact":
                st["salvo_impacts_suffered"] += 1
            elif reason == "cm_spoof":
                st["cm_spoofs"] += 1

        for fac_key, grp in (("alpha", alpha_ships), ("beta", beta_ships)):
            st = stats[fac_key]
            for s in grp:
                dt_k = float(s.systems.drive_temp_k)
                hs_k = float(s.systems.heatsink_temp_k)
                if dt_k > st["peak_drive_temp_k"]:
                    st["peak_drive_temp_k"] = dt_k
                if hs_k > st["peak_heatsink_temp_k"]:
                    st["peak_heatsink_temp_k"] = hs_k
                if dt_k >= float(s.systems.t_warn_k) or hs_k >= float(s.systems.heatsink_max_k) * 0.92:
                    st["thermal_tripped"] = True

        rel_pos = sub(b_lead.motion.position, a_lead.motion.position)
        dist = norm(rel_pos)
        if dist < min_range_m:
            min_range_m = dist
        if dist > 1.0:
            los = (rel_pos[0] / dist, rel_pos[1] / dist, rel_pos[2] / dist)
            rel_vel = sub(b_lead.motion.velocity, a_lead.motion.velocity)
            closing_mps = max(0.0, -dot(rel_vel, los))
            a_accel = max(0.5, float(a_lead.systems.main_max_n) / max(100.0, float(a_lead.systems.mass_kg)))
            b_accel = max(0.5, float(b_lead.systems.main_max_n) / max(100.0, float(b_lead.systems.mass_kg)))
            stop_a = (closing_mps * closing_mps) / (2.0 * a_accel)
            stop_b = (closing_mps * closing_mps) / (2.0 * b_accel)
            min_flip_margin_alpha = min(min_flip_margin_alpha, dist - stop_a)
            min_flip_margin_beta = min(min_flip_margin_beta, dist - stop_b)

        if step_idx == 1 or step_idx % sample_stride == 0 or sim.finished:
            curve_ticks.append(sim.tick)
            curve_range.append(round(dist, 1))
            curve_alpha_heat.append(round(max(float(s.systems.heatsink_temp_k) for s in alpha_ships), 1))
            curve_beta_heat.append(round(max(float(s.systems.heatsink_temp_k) for s in beta_ships), 1))

        if sim.finished:
            break

    outcome_raw = str(sim.outcome or ("FINISHED" if sim.finished else "TIMEOUT_DRAW")).upper()
    if "ALPHA" in outcome_raw or (all(s.subsystems.mission_kill() for s in beta_ships) and not all(s.subsystems.mission_kill() for s in alpha_ships)):
        winner = "alpha"
    elif "BETA" in outcome_raw or (all(s.subsystems.mission_kill() for s in alpha_ships) and not all(s.subsystems.mission_kill() for s in beta_ships)):
        winner = "beta"
    else:
        winner = "draw"

    end_fuel_alpha = sum(float(s.systems.main_fuel_kg) for s in alpha_ships)
    end_fuel_beta = sum(float(s.systems.main_fuel_kg) for s in beta_ships)
    alpha_health = sum(_ship_mean_health(s) for s in alpha_ships) / len(alpha_ships)
    beta_health = sum(_ship_mean_health(s) for s in beta_ships) / len(beta_ships)

    for fac_key in ("alpha", "beta"):
        # Clamp railgun hits <= railgun_fired so combined event counting never exceeds 100%
        stats[fac_key]["railgun_hits"] = min(stats[fac_key]["railgun_fired"], stats[fac_key]["railgun_hits"])

    return {
        "seed": int(seed),
        "winner": winner,
        "outcome": outcome_raw,
        "ticks": int(sim.tick),
        "duration_s": round(sim.tick / HZ, 2),
        "min_range_m": round(min_range_m, 1),
        "min_flip_margin_alpha_m": round(min_flip_margin_alpha, 1),
        "min_flip_margin_beta_m": round(min_flip_margin_beta, 1),
        "alpha_fuel_used_kg": round(max(0.0, init_fuel["alpha"] - end_fuel_alpha), 2),
        "beta_fuel_used_kg": round(max(0.0, init_fuel["beta"] - end_fuel_beta), 2),
        "alpha_health_pct": round(alpha_health * 100.0, 1),
        "beta_health_pct": round(beta_health * 100.0, 1),
        "health_diff_pct": round(abs(alpha_health - beta_health) * 100.0, 2),
        "alpha_stats": stats["alpha"],
        "beta_stats": stats["beta"],
        "curve": {
            "ticks": curve_ticks,
            "range_m": curve_range,
            "alpha_heat_k": curve_alpha_heat,
            "beta_heat_k": curve_beta_heat,
        },
        "trace_lines": trace_lines if record_trace else None,
    }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


# --- Catmull-Rom Camera Spline Evaluator (Shared 1:1 Contract with ReplayTheatre GDScript) ---


def _catmull_rom_scalar(p0: float, p1: float, p2: float, p3: float, u: float) -> float:
    u2 = u * u
    u3 = u2 * u
    return 0.5 * (
        (2.0 * p1)
        + (-p0 + p2) * u
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
    )


def _catmull_rom_vec3(v0: list[float], v1: list[float], v2: list[float], v3: list[float], u: float) -> list[float]:
    return [round(_catmull_rom_scalar(v0[i], v1[i], v2[i], v3[i], u), 4) for i in range(3)]


def validate_replay_spline_manifest(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a Replay Director Catmull-Rom camera spline manifest (`.cam.json`)."""
    if not isinstance(data, dict):
        raise ValueError("spline_manifest_must_be_object")
    replay_id = validate_identifier(data.get("replay_id") or "replay_spline_01", "replay_id")
    raw_kfs = data.get("keyframes")
    if not isinstance(raw_kfs, list) or len(raw_kfs) > 64:
        raise ValueError("keyframes_must_be_list_up_to_64")

    cleaned: list[dict[str, Any]] = []
    seen_ticks: set[int] = set()
    for idx, kf in enumerate(raw_kfs):
        if not isinstance(kf, dict):
            raise ValueError(f"keyframe_must_be_object:{idx}")
        t = int(_bound(kf.get("tick", 0), 0, 1_000_000, f"keyframes[{idx}].tick"))
        if t in seen_ticks:
            raise ValueError(f"duplicate_keyframe_tick:{t}")
        seen_ticks.add(t)
        off = kf.get("offset_m", [-42.0, 18.0, 46.0])
        look = kf.get("look_offset_m", [0.0, 0.0, -8.0])
        if not isinstance(off, (list, tuple)) or len(off) != 3:
            raise ValueError(f"invalid_offset_m:{idx}")
        if not isinstance(look, (list, tuple)) or len(look) != 3:
            raise ValueError(f"invalid_look_offset_m:{idx}")
        off_v = [round(_bound(off[a], -25000.0, 25000.0, f"keyframes[{idx}].offset_m"), 3) for a in range(3)]
        look_v = [round(_bound(look[a], -25000.0, 25000.0, f"keyframes[{idx}].look_offset_m"), 3) for a in range(3)]
        fov = round(_bound(kf.get("fov_deg", 62.0), 25.0, 110.0, f"keyframes[{idx}].fov_deg"), 2)
        label = str(kf.get("label") or f"KF_{idx + 1}").strip()[:32]
        cleaned.append({
            "tick": t,
            "offset_m": off_v,
            "look_offset_m": look_v,
            "fov_deg": fov,
            "label": label,
        })

    cleaned.sort(key=lambda k: k["tick"])
    return {
        "format_version": 1,
        "replay_id": replay_id,
        "hide_hud_default": bool(data.get("hide_hud_default", False)),
        "default_speed": round(_bound(data.get("default_speed", 1.0), 0.1, 8.0, "default_speed"), 2),
        "keyframes": cleaned,
    }


def evaluate_catmull_rom_spline(keyframes: list[dict[str, Any]], tick: float) -> dict[str, Any]:
    """Evaluate C^1-continuous Catmull-Rom camera pose & FOV at arbitrary fractional `tick`."""
    if not keyframes:
        return {
            "tick": float(tick),
            "offset_m": [-38.0, 16.0, 44.0],
            "look_offset_m": [0.0, 0.0, -6.0],
            "fov_deg": 62.0,
        }
    kfs = sorted(keyframes, key=lambda k: int(k["tick"]))
    if len(kfs) == 1 or tick <= float(kfs[0]["tick"]):
        first = kfs[0]
        return {
            "tick": float(tick),
            "offset_m": list(first["offset_m"]),
            "look_offset_m": list(first["look_offset_m"]),
            "fov_deg": float(first["fov_deg"]),
        }
    if tick >= float(kfs[-1]["tick"]):
        last = kfs[-1]
        return {
            "tick": float(tick),
            "offset_m": list(last["offset_m"]),
            "look_offset_m": list(last["look_offset_m"]),
            "fov_deg": float(last["fov_deg"]),
        }

    seg_idx = 0
    for i in range(len(kfs) - 1):
        if float(kfs[i]["tick"]) <= tick <= float(kfs[i + 1]["tick"]):
            seg_idx = i
            break

    k1 = kfs[seg_idx]
    k2 = kfs[seg_idx + 1]
    k0 = kfs[max(0, seg_idx - 1)]
    k3 = kfs[min(len(kfs) - 1, seg_idx + 2)]

    span = max(1e-6, float(k2["tick"]) - float(k1["tick"]))
    u = max(0.0, min(1.0, (float(tick) - float(k1["tick"])) / span))

    off = _catmull_rom_vec3(k0["offset_m"], k1["offset_m"], k2["offset_m"], k3["offset_m"], u)
    look = _catmull_rom_vec3(k0["look_offset_m"], k1["look_offset_m"], k2["look_offset_m"], k3["look_offset_m"], u)
    fov = round(
        max(25.0, min(110.0, _catmull_rom_scalar(float(k0["fov_deg"]), float(k1["fov_deg"]), float(k2["fov_deg"]), float(k3["fov_deg"]), u))),
        3,
    )
    return {
        "tick": float(tick),
        "offset_m": off,
        "look_offset_m": look,
        "fov_deg": fov,
    }


def build_default_cinematic_spline(replay_id: str, total_ticks: int, orbit_d: float = 58.0) -> dict[str, Any]:
    """Generate a 4-keyframe dramatic machinima flyby Catmull-Rom spline spanning `[0, total_ticks]`."""
    end_t = max(60, int(total_ticks))
    t1 = int(round(end_t * 0.30))
    t2 = int(round(end_t * 0.68))
    return validate_replay_spline_manifest({
        "replay_id": replay_id,
        "hide_hud_default": False,
        "default_speed": 1.0,
        "keyframes": [
            {
                "tick": 1,
                "offset_m": [round(-orbit_d * 0.72, 2), round(orbit_d * 0.28, 2), round(orbit_d * 0.92, 2)],
                "look_offset_m": [0.0, 0.0, round(-orbit_d * 0.22, 2)],
                "fov_deg": 66.0,
                "label": "BOW_ESTABLISH",
            },
            {
                "tick": t1,
                "offset_m": [round(orbit_d * 0.95, 2), round(orbit_d * 0.42, 2), round(-orbit_d * 0.20, 2)],
                "look_offset_m": [0.0, 1.5, round(-orbit_d * 0.30, 2)],
                "fov_deg": 54.0,
                "label": "FLANK_SALVO",
            },
            {
                "tick": t2,
                "offset_m": [round(orbit_d * 0.38, 2), round(-orbit_d * 0.22, 2), round(-orbit_d * 0.88, 2)],
                "look_offset_m": [0.0, 0.0, round(orbit_d * 0.15, 2)],
                "fov_deg": 48.0,
                "label": "PROW_RAIL_CLOSE",
            },
            {
                "tick": end_t,
                "offset_m": [round(-orbit_d * 1.15, 2), round(orbit_d * 0.85, 2), round(orbit_d * 1.05, 2)],
                "look_offset_m": [0.0, 0.0, 0.0],
                "fov_deg": 64.0,
                "label": "TACTICAL_OUTRO",
            },
        ],
    })


def run_proving_grounds(cfg: dict[str, Any], *, content_dir: str | Path | None = None) -> dict[str, Any]:
    """Execute deterministic N-seed Monte Carlo combat duels and optionally save median `.jsonl` replay."""
    t_start = time.perf_counter()
    cdir = resolve_content_dir(content_dir)
    resolved = evaluate_proving_config(cfg, content_dir=cdir)
    n_seeds = int(resolved["seeds"])
    seed_list = [int(resolved["seed_start"]) + i for i in range(n_seeds)]
    worker_tasks = [(resolved, s, str(cdir), False) for s in seed_list]

    seed_results: list[dict[str, Any]] = []
    use_pool = n_seeds >= 4 and (hasattr(os, "fork") or "forkserver" in multiprocessing.get_all_start_methods())
    if use_pool:
        try:
            start_method = "fork" if (hasattr(os, "fork") and threading.active_count() <= 1) else "forkserver"
            ctx = multiprocessing.get_context(start_method)
            workers = min(n_seeds, max(1, (os.cpu_count() or 4)))
            with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
                seed_results = list(pool.map(_simulate_seed_worker, worker_tasks))
        except Exception:
            seed_results = [_simulate_seed_worker(t) for t in worker_tasks]
    else:
        seed_results = [_simulate_seed_worker(t) for t in worker_tasks]

    # Sort strictly by seed for 100% deterministic output order regardless of OS scheduling
    seed_results.sort(key=lambda r: int(r["seed"]))

    alpha_wins = sum(1 for r in seed_results if r["winner"] == "alpha")
    beta_wins = sum(1 for r in seed_results if r["winner"] == "beta")
    draws = sum(1 for r in seed_results if r["winner"] == "draw")

    decisive = [r for r in seed_results if r["winner"] in ("alpha", "beta")]
    ttk_ticks_sorted = sorted(float(r["ticks"]) for r in decisive) if decisive else sorted(float(r["ticks"]) for r in seed_results)
    median_ttk_ticks = int(round(_percentile(ttk_ticks_sorted, 50.0)))
    p95_ttk_ticks = int(round(_percentile(ttk_ticks_sorted, 95.0)))

    def _agg_side(side: str) -> dict[str, Any]:
        rf = sum(int(r[f"{side}_stats"]["railgun_fired"]) for r in seed_results)
        rh = sum(int(r[f"{side}_stats"]["railgun_hits"]) for r in seed_results)
        tl = sum(int(r[f"{side}_stats"]["torpedoes_launched"]) for r in seed_results)
        inc = sum(int(r[f"{side}_stats"]["incoming_salvos"]) for r in seed_results)
        pdc_int = sum(int(r[f"{side}_stats"]["pdc_intercepts"]) for r in seed_results)
        imp = sum(int(r[f"{side}_stats"]["salvo_impacts_suffered"]) for r in seed_results)
        cms = sum(int(r[f"{side}_stats"]["cm_spoofs"]) for r in seed_results)
        peak_hs = max(float(r[f"{side}_stats"]["peak_heatsink_temp_k"]) for r in seed_results)
        peak_dt = max(float(r[f"{side}_stats"]["peak_drive_temp_k"]) for r in seed_results)
        trips = sum(1 for r in seed_results if r[f"{side}_stats"]["thermal_tripped"])
        fuel_mean = statistics.mean(float(r[f"{side}_fuel_used_kg"]) for r in seed_results)
        flip_mean = statistics.mean(float(r[f"min_flip_margin_{side}_m"]) for r in seed_results)
        hp_mean = statistics.mean(float(r[f"{side}_health_pct"]) for r in seed_results)
        return {
            "railgun_fired": rf,
            "railgun_hits": rh,
            "railgun_hit_pct": round((rh / rf * 100.0) if rf > 0 else 0.0, 1),
            "torpedoes_launched": tl,
            "incoming_salvos": inc,
            "pdc_intercepts": pdc_int,
            "pdc_intercept_pct": round((min(inc, pdc_int) / inc * 100.0) if inc > 0 else 0.0, 1),
            "salvo_impacts_suffered": imp,
            "cm_spoofs": cms,
            "peak_heatsink_k": round(peak_hs, 1),
            "peak_drive_temp_k": round(peak_dt, 1),
            "thermal_trip_seeds": trips,
            "thermal_trip_rate_pct": round(trips / n_seeds * 100.0, 1),
            "mean_fuel_used_kg": round(fuel_mean, 2),
            "mean_min_flip_margin_m": round(flip_mean, 1),
            "mean_surviving_health_pct": round(hp_mean, 1),
        }

    # Select representative seed: closest to median TTK among decisive fights, else closest health differential
    if decisive:
        rep_seed_row = min(decisive, key=lambda r: (abs(int(r["ticks"]) - median_ttk_ticks), int(r["seed"])))
    else:
        rep_seed_row = min(seed_results, key=lambda r: (float(r["health_diff_pct"]), int(r["seed"])))
    rep_seed = int(rep_seed_row["seed"])

    replay_meta: dict[str, Any] | None = None
    if resolved["save_replay"] and resolved["replay_id"]:
        rep_full = _simulate_seed_worker((resolved, rep_seed, str(cdir), True))
        trace_lines = rep_full.get("trace_lines") or []
        rep_dir = cdir / "replays"
        rep_dir.mkdir(parents=True, exist_ok=True)
        rep_id = resolved["replay_id"]
        trace_path = rep_dir / f"{rep_id}.jsonl"
        tmp_trace = rep_dir / f".{rep_id}.jsonl.tmp"
        tmp_trace.write_text("\n".join(trace_lines) + "\n", encoding="utf-8")
        tmp_trace.replace(trace_path)

        spline_doc = build_default_cinematic_spline(rep_id, int(rep_full["ticks"]))
        cam_path = rep_dir / f"{rep_id}.cam.json"
        tmp_cam = rep_dir / f".{rep_id}.cam.json.tmp"
        tmp_cam.write_text(json.dumps(spline_doc, indent=2) + "\n", encoding="utf-8")
        tmp_cam.replace(cam_path)

        meta_doc = {
            "replay_id": rep_id,
            "title": f"{resolved['alpha_hull_id']} vs {resolved['beta_hull_id']} (Seed {rep_seed} · {rep_full['winner'].upper()})",
            "mode": resolved["mode"],
            "alpha_hull_id": resolved["alpha_hull_id"],
            "beta_hull_id": resolved["beta_hull_id"],
            "representative_seed": rep_seed,
            "winner": rep_full["winner"],
            "ticks": int(rep_full["ticks"]),
            "duration_s": float(rep_full["duration_s"]),
            "trace_path": str(trace_path),
            "spline_path": str(cam_path),
            "byte_size": trace_path.stat().st_size,
        }
        meta_path = rep_dir / f"{rep_id}.meta.json"
        meta_path.write_text(json.dumps(meta_doc, indent=2) + "\n", encoding="utf-8")
        replay_meta = meta_doc

    # Clean trace_lines from seed rows before returning JSON
    clean_seeds = []
    for r in seed_results:
        rc = dict(r)
        rc.pop("trace_lines", None)
        clean_seeds.append(rc)

    elapsed_s = round(time.perf_counter() - t_start, 3)
    return {
        "ok": True,
        "config": resolved,
        "elapsed_s": elapsed_s,
        "seeds_run": n_seeds,
        "alpha_wins": alpha_wins,
        "beta_wins": beta_wins,
        "draws": draws,
        "alpha_win_rate_pct": round(alpha_wins / n_seeds * 100.0, 1),
        "beta_win_rate_pct": round(beta_wins / n_seeds * 100.0, 1),
        "draw_rate_pct": round(draws / n_seeds * 100.0, 1),
        "median_ttk_ticks": median_ttk_ticks,
        "p95_ttk_ticks": p95_ttk_ticks,
        "median_ttk_s": round(median_ttk_ticks / HZ, 2),
        "p95_ttk_s": round(p95_ttk_ticks / HZ, 2),
        "representative_seed": rep_seed,
        "representative_curve": copy.deepcopy(rep_seed_row["curve"]),
        "alpha_summary": _agg_side("alpha"),
        "beta_summary": _agg_side("beta"),
        "seed_results": clean_seeds,
        "replay": replay_meta,
    }


def list_saved_replays(content_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """List saved `.jsonl` Proving Grounds & flight replays in `content/replays/`."""
    cdir = resolve_content_dir(content_dir)
    rep_dir = cdir / "replays"
    if not rep_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(rep_dir.glob("*.jsonl")):
        if p.is_symlink() or p.name.startswith("."):
            continue
        rid = p.stem
        meta_p = rep_dir / f"{rid}.meta.json"
        cam_p = rep_dir / f"{rid}.cam.json"
        meta: dict[str, Any] = {}
        if meta_p.is_file() and not meta_p.is_symlink():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        kf_count = 0
        if cam_p.is_file() and not cam_p.is_symlink():
            try:
                cdoc = json.loads(cam_p.read_text(encoding="utf-8"))
                kf_count = len(cdoc.get("keyframes") or ())
            except Exception:
                kf_count = 0
        out.append({
            "replay_id": rid,
            "title": str(meta.get("title") or rid),
            "winner": str(meta.get("winner") or ""),
            "ticks": int(meta.get("ticks") or 0),
            "duration_s": float(meta.get("duration_s") or 0.0),
            "trace_path": str(p),
            "has_spline": cam_p.is_file(),
            "keyframe_count": kf_count,
            "byte_size": p.stat().st_size,
        })
    return out


def get_replay_spline(replay_id: str, *, content_dir: str | Path | None = None) -> dict[str, Any]:
    rid = validate_identifier(replay_id, "replay_id")
    cdir = resolve_content_dir(content_dir)
    rep_dir = cdir / "replays"
    trace_p = rep_dir / f"{rid}.jsonl"
    if not trace_p.is_file() or trace_p.is_symlink():
        raise KeyError(f"unknown_replay:{rid}")
    cam_p = rep_dir / f"{rid}.cam.json"
    if cam_p.is_file() and not cam_p.is_symlink():
        return validate_replay_spline_manifest(json.loads(cam_p.read_text(encoding="utf-8")))
    meta_p = rep_dir / f"{rid}.meta.json"
    ticks = 600
    if meta_p.is_file():
        try:
            ticks = max(60, int(json.loads(meta_p.read_text(encoding="utf-8")).get("ticks", 600)))
        except Exception:
            ticks = 600
    return build_default_cinematic_spline(rid, ticks)


def save_replay_spline(replay_id: str, spline_data: dict[str, Any], *, content_dir: str | Path | None = None) -> dict[str, Any]:
    rid = validate_identifier(replay_id, "replay_id")
    cdir = resolve_content_dir(content_dir)
    rep_dir = cdir / "replays"
    rep_dir.mkdir(parents=True, exist_ok=True)
    doc_in = dict(spline_data or {})
    doc_in["replay_id"] = rid
    validated = validate_replay_spline_manifest(doc_in)
    cam_p = rep_dir / f"{rid}.cam.json"
    tmp_p = rep_dir / f".{rid}.cam.json.tmp"
    tmp_p.write_text(json.dumps(validated, indent=2) + "\n", encoding="utf-8")
    tmp_p.replace(cam_p)
    return {"ok": True, "replay_id": rid, "path": str(cam_p), "spline": validated}
