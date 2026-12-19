"""Authoritative static mission brief and compact live ship-situation status (PU-18 / ADR-092)."""

from __future__ import annotations

import math
from typing import Any

from .motion import norm, sub

DT = 1.0 / 60.0

_ACRONYM_MAP = {
    "pdc": "PDC",
    "rcs": "RCS",
    "iff": "IFF",
    "ew": "EW",
    "ecw": "ECW",
    "cic": "CIC",
    "sos": "SOS",
    "dc": "DC",
    "eva": "EVA",
    "ir": "IR",
    "em": "EM",
    "lidar": "LIDAR",
    "ladar": "LADAR",
    "hq": "HQ",
}


def humanize_id(raw: str | None) -> str:
    """Turn a snake_case identifier into clean display text with no underscores."""
    if not raw:
        return ""
    text = str(raw).strip().replace("-", "_")
    parts = [p for p in text.split("_") if p]
    out: list[str] = []
    for p in parts:
        low = p.lower()
        if low in _ACRONYM_MAP:
            out.append(_ACRONYM_MAP[low])
        elif p.isdigit():
            out.append(p)
        else:
            out.append(p[:1].upper() + p[1:].lower())
    return " ".join(out)


def _fmt_dist(m: float) -> str:
    if not math.isfinite(m):
        return "--"
    if m >= 100_000.0:
        return f"{m / 1000.0:.0f} km"
    if m >= 1_000.0:
        return f"{m / 1000.0:.1f} km"
    return f"{m:.0f} m"


def _fmt_time(sec: float) -> str:
    s = max(0, int(round(sec)))
    mins, rem = divmod(s, 60)
    if mins >= 60:
        hrs, m2 = divmod(mins, 60)
        return f"{hrs}h {m2:02d}m"
    return f"{mins}:{rem:02d}"


def _campaign_cond_label(vc: dict[str, Any]) -> str:
    kind = str(vc.get("kind", ""))
    if kind == "dock_berth":
        berth = humanize_id(vc.get("berth_id") or "station berth")
        tether = vc.get("tether_target_id")
        if tether:
            return f"Tow {humanize_id(tether)} and dock at {berth}"
        return f"Dock cleanly at {berth}"
    if kind == "neutralize_contacts":
        cids = [humanize_id(c) for c in (vc.get("contact_ids") or ())]
        allow_pac = bool(vc.get("allow_pacified", False))
        verb = "Neutralize or pacify" if allow_pac else "Disable"
        return f"{verb} {', '.join(cids)}" if cids else f"{verb} hostile threats"
    if kind == "dwell_target":
        tgt = humanize_id(vc.get("target_id") or "target")
        rad = float(vc.get("radius_m", 120.0))
        spd = float(vc.get("speed_mps", 5.0))
        return f"Hold within {rad:.0f} m of {tgt} (< {spd:.1f} m/s)"
    if kind == "tether_contact":
        return f"Attach magnetic tether to {humanize_id(vc.get('target_id'))}"
    if kind == "recover_black_box":
        return f"Recover black box {humanize_id(vc.get('black_box_id'))}"
    if kind == "transfer_completed":
        cnt = int(vc.get("min_count", 1))
        return f"Complete {cnt} underway resupply transfer" + ("s" if cnt != 1 else "")
    if kind == "flag_set":
        flag = str(vc.get("flag", ""))
        if flag == "passed_inspection":
            return "Pass picket IFF inspection cleanly"
        return f"Achieve {humanize_id(flag)}"
    if kind == "survive_ticks":
        secs = int(vc.get("ticks", 600)) / 60.0
        return f"Survive for {_fmt_time(secs)}"
    return humanize_id(kind)


def _derive_win_loss_defaults(manifest: dict[str, Any]) -> tuple[list[str], list[str], str, str, list[dict[str, str]]]:
    obj = manifest.get("objective") or {}
    otype = str(obj.get("type", ""))
    wins: list[str] = []
    losses: list[str] = []
    role_hint = "Helm · Manage throttle, attitude, and braking margin"
    summary = str(manifest.get("briefing") or "").strip()
    if not summary:
        narr = manifest.get("narrative")
        if isinstance(narr, dict) and narr.get("briefing"):
            summary = str(narr["briefing"]).strip()
    landmarks: list[dict[str, str]] = []
    seen_lm: set[str] = set()

    def _add_lm(cid: str | None, kind: str) -> None:
        if not cid or cid in seen_lm:
            return
        seen_lm.add(cid)
        landmarks.append({"id": str(cid), "label": humanize_id(cid), "kind": kind})

    if otype == "beacon_dwell":
        tgt = str(obj.get("target_id", "beacon"))
        rad = float(obj.get("radius_m", 25.0))
        spd = float(obj.get("speed_mps", 0.5))
        dwell_s = int(obj.get("dwell_ticks", 180)) / 60.0
        wins.append(f"Hold within {rad:.0f} m of {humanize_id(tgt)} at < {spd:.1f} m/s for {dwell_s:.0f} s")
        if manifest.get("stranded_loss_enabled", False) or obj.get("stranded_loss_enabled", False):
            losses.append("Stranded with zero main and RCS propellant outside target")
        losses.append("Ship hull or drive destroyed")
        _add_lm(tgt, "target")
        if not summary:
            summary = f"Accelerate, flip retrograde to brake, and hold station at {humanize_id(tgt)}."
    elif otype == "dock_or_abort":
        bid = str(obj.get("berth_id", "berth"))
        abid = str(obj.get("abort_id", "abort_buoy"))
        wins.append(f"Hard-latch onto {humanize_id(bid)} within docking corridor")
        wins.append(f"OR abort safely and hold at {humanize_id(abid)}")
        losses.append("Ship disabled or stranded with zero propellant")
        role_hint = "Helm + Engineering · Manage degraded power bank & heat soak"
        _add_lm(bid, "berth")
        _add_lm(abid, "abort")
        if not summary:
            summary = f"Approach {humanize_id(bid)} under degraded systems, or divert to {humanize_id(abid)}."
    elif otype == "rescue_hold":
        tgt = str(obj.get("target_id", "target"))
        rad = float(obj.get("radius_m", 50.0))
        dl = float(obj.get("deadline_s", 600.0))
        wins.append(f"Hold within {rad:.0f} m of {humanize_id(tgt)} to complete rescue")
        losses.append(f"Deadline expired ({_fmt_time(dl)})")
        losses.append("Ship destroyed")
        role_hint = "Helm + Ops · Close fast, match velocity, and hold steady"
        _add_lm(tgt, "rescue")
        if not summary:
            summary = f"Rendezvous with {humanize_id(tgt)} and hold station before {_fmt_time(dl)}."
    elif otype == "encounter_survive_or_neutralize":
        hid = str(obj.get("hostile_id", "hostile"))
        sid = str(obj.get("safe_id", "safe_zone"))
        wins.append(f"Neutralize {humanize_id(hid)}")
        wins.append(f"OR reach and hold at {humanize_id(sid)}")
        losses.append("Own ship mission-killed")
        role_hint = "Helm + Ops + Engineering · Track, lock, manage PDC & heat"
        _add_lm(hid, "hostile")
        _add_lm(sid, "safe")
        if not summary:
            summary = f"Survive contact with {humanize_id(hid)} by disabling it or escaping to {humanize_id(sid)}."
    elif otype == "fleet_coop":
        hid = obj.get("hostile_id")
        bid = obj.get("berth_id")
        if hid:
            wins.append(f"Disable {humanize_id(hid)} with allied fleet")
            _add_lm(hid, "hostile")
        if bid:
            wins.append(f"OR dock an allied hull at {humanize_id(bid)}")
            _add_lm(bid, "berth")
        losses.append("All allied vessels mission-killed")
        role_hint = "Multi-Ship Co-op · Coordinate escorts, fire control, and resupply"
        if not summary:
            summary = "Coordinate allied ships to neutralize hostiles or secure station docking."
    elif otype == "fleet_skirmish":
        wins.append("Disable all opposing faction vessels")
        losses.append("All friendly vessels mission-killed")
        role_hint = "Combat · Manage lock-on, ripple salvos, PDC arcs & thermal load"
        if not summary:
            summary = "Engage opposing ships in Newtonian vacuum combat until the enemy force is neutralized."
    elif otype == "sector_sandbox":
        bid = str(obj.get("berth_id", "berth"))
        wins.append("Open sandbox · Accept contracts, salvage cargo, or refit at stations")
        losses.append("Ship destroyed (recover via checkpoint or restart)")
        role_hint = "Free Flight · Use Helm Nav [F11], Dock/Service, and Salvage Grapple [T]"
        _add_lm(bid, "berth")
        if not summary:
            summary = f"Free-roam Belt sector centered on {humanize_id(bid)} with contracts, docking, and salvage."
    elif otype == "ship_shakedown":
        wins.append("Complete all 12 Ship Shakedown commissioning gates")
        losses.append("No fail state in shakedown · Reset or retry any gate freely")
        role_hint = "Training · Follow the spotlight prompts one step at a time"
        _add_lm(obj.get("target_id"), "target")
        _add_lm(obj.get("berth_id"), "berth")
        if not summary:
            summary = "Guided 12-gate certification covering thrust, RCS, flip-and-burn braking, and docking."
    elif otype == "campaign_mission":
        vcs = obj.get("victory_conditions") or ()
        mode = str(obj.get("victory_mode", "any")).lower()
        for idx, vc in enumerate(vcs):
            lbl = _campaign_cond_label(vc)
            if idx > 0 and mode == "any":
                lbl = f"OR {lbl}"
            wins.append(lbl)
            for ck in ("berth_id", "target_id", "tether_target_id"):
                if vc.get(ck):
                    lm_id = str(vc[ck])
                    lm_kind = "refuel" if ("refuel" in lm_id.lower() or "cache" in lm_id.lower()) else ("berth" if ck == "berth_id" else "target")
                    _add_lm(lm_id, lm_kind)
            for cid in vc.get("contact_ids") or ():
                _add_lm(cid, "hostile")
        fcfg = obj.get("failure_conditions") or {}
        if fcfg.get("fail_if_all_ships_lost", True):
            losses.append("All player ships mission-killed")
        if "deadline_s" in fcfg:
            losses.append(f"Mission timer expires ({_fmt_time(float(fcfg['deadline_s']))})")
        for ff in fcfg.get("fail_on_flags") or ():
            losses.append(f"Failure triggered: {humanize_id(ff)}")
        if fcfg.get("fail_on_flag"):
            losses.append(f"Failure triggered: {humanize_id(fcfg['fail_on_flag'])}")
        role_hint = "Campaign Sortie · Monitor Comms [F2], Ops [F7], and Engineering [F6]"
        if not summary:
            summary = manifest.get("title") or humanize_id(manifest.get("scenario_id"))
    elif otype == "tactical_watch":
        op_id = str(obj.get("operation", "tactical"))
        wins.append(f"Complete {humanize_id(op_id)} tactical watch objectives")
        losses.append("Critical station failure, civilian loss, or ship disabled")
        role_hint = "Tactical / CIC [\\] · Use Probes, LIDAR, Fire Control, and PDCs"
        if not summary:
            summary = f"Execute {humanize_id(op_id)} from CIC Tactical Watch."
    else:
        wins.append("Complete scenario objective")
        losses.append("Ship disabled")

    # Add notable refuel caches or stations from contacts if not already listed
    for c in manifest.get("contacts") or ():
        cid = str(c.get("id", ""))
        ckind = str(c.get("kind", ""))
        if "refuel" in cid.lower() or "cache" in cid.lower():
            _add_lm(cid, "refuel")
        elif ckind == "berth" and len(landmarks) < 3:
            _add_lm(cid, "berth")

    return wins[:4], losses[:4], role_hint, summary, landmarks[:4]


def build_mission_brief(manifest: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic static mission brief metadata for hello/UI (0 B Wire v3 delta)."""
    obj = manifest.get("objective") or {}
    otype = str(obj.get("type", ""))
    def_wins, def_losses, def_role, def_summary, def_landmarks = _derive_win_loss_defaults(manifest)

    wins = [str(w).strip() for w in (manifest.get("win_conditions") or ()) if str(w).strip()] or def_wins
    losses = [str(x).strip() for x in (manifest.get("loss_conditions") or ()) if str(x).strip()] or def_losses
    role_hint = str(manifest.get("role_hint") or "").strip() or def_role
    summary = str(manifest.get("briefing") or "").strip() or def_summary
    raw_lms = manifest.get("key_landmarks")
    if isinstance(raw_lms, list) and raw_lms:
        landmarks = [
            {
                "id": str(item.get("id", "")),
                "label": str(item.get("label") or humanize_id(item.get("id"))),
                "kind": str(item.get("kind", "landmark")),
            }
            for item in raw_lms[:4]
            if isinstance(item, dict) and item.get("id")
        ]
    else:
        landmarks = def_landmarks

    return {
        "mission_id": str(manifest.get("scenario_id", "")),
        "title": str(manifest.get("title") or humanize_id(manifest.get("scenario_id"))),
        "objective_kind": otype,
        "summary": summary[:240],
        "role_hint": role_hint[:120],
        "win_conditions": [w[:110] for w in wins[:4]],
        "loss_conditions": [x[:110] for x in losses[:4]],
        "victory_mode": str(obj.get("victory_mode", "any")).lower(),
        "key_landmarks": landmarks,
    }


def _evaluate_campaign_checklist(world: Any, p_ship: Any, obj: dict[str, Any]) -> list[int]:
    """Pure read-only evaluation of campaign victory conditions without mutating dwell counters."""
    out: list[int] = []
    for cond in obj.get("victory_conditions") or ():
        kind = str(cond.get("kind", ""))
        done = False
        if kind == "dock_berth":
            bid = cond.get("berth_id")
            tether_req = cond.get("tether_target_id")
            for s in world.ships.values():
                if s.docking.latched and s.docking.berth and (not bid or s.docking.berth.id == bid):
                    if tether_req and not (s.tether.state == "ATTACHED" and s.tether.target_id == tether_req):
                        continue
                    done = True
                    break
            if not done and tether_req and bid:
                berth_c = world._find_contact(bid)
                tgt_c = world._find_contact(tether_req)
                if berth_c and tgt_c and norm(sub(tuple(tgt_c["position_m"]), tuple(berth_c["position_m"]))) <= 250.0:
                    done = any(s.docking.latched and s.docking.berth and s.docking.berth.id == bid for s in world.ships.values())
        elif kind == "neutralize_contacts":
            cids = cond.get("contact_ids") or ()
            allow_pac = bool(cond.get("allow_pacified", False))
            done = bool(cids)
            for cid in cids:
                c = world._find_contact(cid)
                if c is None:
                    continue
                if allow_pac and not c.get("hostile", False):
                    continue
                subs = c.get("subsystems")
                if not (subs and subs.mission_kill()):
                    done = False
                    break
        elif kind == "dwell_target":
            done = p_ship.dwell_ticks >= int(cond.get("dwell_ticks", 60))
        elif kind == "tether_contact":
            tid = cond.get("target_id")
            done = any(s.tether.state == "ATTACHED" and s.tether.target_id == tid for s in world.ships.values())
        elif kind == "recover_black_box":
            done = str(cond.get("black_box_id", "")) in world.narrative.recovered_black_boxes
        elif kind == "transfer_completed":
            done = world.transfer_completed_count >= int(cond.get("min_count", 1))
        elif kind == "flag_set":
            done = bool(world.narrative.flags.get(str(cond.get("flag", ""))))
        elif kind == "survive_ticks":
            done = world.tick >= int(cond.get("ticks", 0))
        out.append(1 if done else 0)
    return out


def build_mission_status(
    world: Any,
    ship: Any,
    brief: dict[str, Any],
    *,
    nav_guidance: dict[str, Any] | None = None,
    distance_m: float | None = 0.0,
    closing_mps: float | None = 0.0,
    threats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build ultra-compact live mission progress + overall ship situation digest (<= 200 B)."""
    obj = world.manifest.get("objective") or {}
    otype = str(obj.get("type", ""))
    sys = ship.systems
    dist_val = float(distance_m) if distance_m is not None else 0.0
    closing_val = float(closing_mps) if closing_mps is not None else 0.0
    warnings: list[str] = []

    # 1. Deadline computation
    deadline_s: float | None = None
    if otype == "rescue_hold" and "deadline_s" in obj:
        deadline_s = float(obj["deadline_s"])
    elif otype == "campaign_mission":
        fcfg = obj.get("failure_conditions") or {}
        if "deadline_s" in fcfg:
            deadline_s = float(fcfg["deadline_s"])
    dl_rem_s: int | None = None
    if deadline_s is not None:
        dl_rem_s = max(0, int(math.ceil(deadline_s - world.tick * DT)))
        if dl_rem_s <= 120:
            warnings.append("DEADLINE")

    # 2. Warnings & ship physical condition audit
    has_breach = any(
        d.breached or d.fire_intensity > 0.05
        for d in getattr(ship.compartments, "decks", {}).values()
    )
    if has_breach:
        warnings.append("BREACH")
    if threats:
        warnings.append("INCOMING")
    if getattr(sys, "thermal_trip", False):
        warnings.append("THERMAL_TRIP")
    elif getattr(sys, "drive_temp_k", 0.0) >= getattr(sys, "t_warn_k", 1100.0):
        warnings.append("HIGH_TEMP")
    fuel_cap = max(1e-6, float(getattr(sys, "main_fuel_cap_kg", 100.0)))
    fuel_kg = float(getattr(sys, "main_fuel_kg", 0.0))
    fuel_frac = fuel_kg / fuel_cap
    if fuel_kg <= 0.05 and not getattr(sys, "unlimited_rcs", False):
        warnings.append("NO_FUEL")
    elif fuel_frac < 0.25:
        warnings.append("LOW_FUEL")
    active_hail = None
    if hasattr(world, "narrative") and world.narrative is not None:
        active_hail = world.narrative.active_hail
    if active_hail is not None:
        warnings.append("HAIL")
    if getattr(sys, "g_loc_active", False) or getattr(sys, "crew_stress", 0.0) >= 0.65:
        warnings.append("G_STRESS")
    brake_neg = bool(
        nav_guidance
        and nav_guidance.get("brake_margin_m") is not None
        and float(nav_guidance["brake_margin_m"]) < 0.0
        and closing_val > 8.0
    )
    if brake_neg:
        warnings.append("BRAKE_NEG")
    if any(b.status in ("DEGRADED", "OFFLINE", "DESTROYED") for b in getattr(sys, "banks", {}).values()):
        warnings.append("DEGRADED")

    # 3. Active objective step string
    chk: list[int] | None = None
    if world.finished:
        step = f"Ended: {humanize_id(world.outcome)}"
    elif otype == "ship_shakedown" and getattr(world, "shakedown", None) is not None:
        g_idx = int(getattr(world.shakedown, "gate_index", 0))
        gates = getattr(world.shakedown, "gates", ())
        g_title = str(gates[g_idx].get("title", "")) if 0 <= g_idx < len(gates) else "Complete"
        step = f"Gate {g_idx + 1}/{max(1, len(gates))}: {g_title}"
    elif otype == "tactical_watch" and getattr(world, "operation", None) is not None:
        op_snap = world.operation.snapshot(world, ship)
        coach = op_snap.get("coach") if isinstance(op_snap, dict) else None
        if isinstance(coach, dict) and coach.get("headline"):
            step = str(coach["headline"])
        else:
            step = str(op_snap.get("status_line") or op_snap.get("stage") or brief["win_conditions"][0])
    elif otype == "beacon_dwell":
        tgt = humanize_id(obj.get("target_id"))
        if ship.dwell_ticks > 0:
            req = max(1, int(obj.get("dwell_ticks", 180)))
            step = f"Holding at {tgt} ({int(100 * ship.dwell_ticks / req)}%)"
        else:
            verb = "Reach" if tgt.lower().startswith("approach ") else "Approach"
            step = f"{verb} {tgt} ({_fmt_dist(dist_val)})"
    elif otype == "rescue_hold":
        tgt = humanize_id(obj.get("target_id"))
        step = f"Hold at {tgt} ({_fmt_dist(dist_val)})"
    elif otype == "dock_or_abort":
        bid = humanize_id(obj.get("berth_id"))
        if ship.docking.latched:
            step = f"Latched at {bid}"
        else:
            step = f"Dock at {bid} ({_fmt_dist(dist_val)}) or Abort"
    elif otype == "encounter_survive_or_neutralize":
        hid = humanize_id(obj.get("hostile_id"))
        sid = humanize_id(obj.get("safe_id"))
        step = f"Disable {hid} or reach {sid}"
    elif otype == "fleet_coop":
        hid = humanize_id(obj.get("hostile_id"))
        step = f"Engage {hid} with allied fleet" if hid else "Coordinate allied ships"
    elif otype == "fleet_skirmish":
        enemies = sum(1 for s in world.ships.values() if s.faction != ship.faction and not s.subsystems.mission_kill())
        step = f"Neutralize opposing hulls ({enemies} active)"
    elif otype == "sector_sandbox":
        active_cid = getattr(ship.sector, "active_contract_id", None)
        if active_cid:
            step = f"Contract: {humanize_id(active_cid)}"
        else:
            step = "Sandbox: Dock, trade, or accept salvage contract"
    elif otype == "campaign_mission":
        chk = _evaluate_campaign_checklist(world, ship, obj)
        vcs = obj.get("victory_conditions") or ()
        first_open = next((idx for idx, v in enumerate(chk) if v == 0), None)
        if first_open is not None and first_open < len(vcs):
            step = _campaign_cond_label(vcs[first_open])
            # Add live range if there's a refuel landmark and fuel is low
            if "LOW_FUEL" in warnings:
                for lm in brief.get("key_landmarks", ()):
                    if lm.get("kind") == "refuel":
                        lc = world._find_contact(lm["id"])
                        if lc:
                            ld = norm(sub(tuple(lc["position_m"]), ship.motion.position))
                            step = f"Refuel at {lm['label']} ({_fmt_dist(ld)})"
                            break
        else:
            step = brief["win_conditions"][0] if brief["win_conditions"] else "Mission active"
    else:
        step = brief["win_conditions"][0] if brief["win_conditions"] else "Active"

    # 4. Overall Ship Situation Digest (plain English, highest urgency first)
    raw_dv = getattr(sys, "remaining_dv_mps", 0.0)
    dv_est = float(raw_dv() if callable(raw_dv) else raw_dv)
    if dv_est <= 0.0 and fuel_kg > 0.0:
        mass_now = max(1.0, float(getattr(sys, "total_mass_kg", getattr(sys, "dry_mass_kg", 1000.0) + fuel_kg)))
        dry_m = max(1.0, mass_now - fuel_kg)
        ve = float(getattr(sys, "main_ve", 0.0))
        if ve > 0.0 and mass_now > dry_m:
            dv_est = ve * math.log(mass_now / dry_m)
    temp_k = float(getattr(sys, "drive_temp_k", 300.0))
    if world.finished:
        sit = f"Sortie ended: {humanize_id(world.outcome)}"
    elif has_breach:
        sit = "HULL BREACH / FIRE · Seal bulkheads & assign DC team"
    elif threats:
        sit = f"INCOMING SALVO ({len(threats)}) · PDC active / evade"
    elif "THERMAL_TRIP" in warnings:
        sit = f"THERMAL TRIP ({temp_k:.0f} K) · Cut drive & extend radiators"
    elif "HAIL" in warnings:
        sit = "INCOMING HAIL · Open Comms [F2] to respond"
    elif "NO_FUEL" in warnings:
        sit = "MAIN FUEL EMPTY · RCS & ballistic coast only"
    elif "BRAKE_NEG" in warnings:
        sit = "OVERSHOOT RISK · Flip retrograde [B] & brake now"
    elif "HIGH_TEMP" in warnings:
        sit = f"DRIVE HOT ({temp_k:.0f} K) · Throttle back or cool"
    elif "G_STRESS" in warnings:
        sit = f"HIGH-G LOAD ({getattr(sys, 'accel_g', 0.0):.1f}G) · Ease throttle / Juice"
    elif "LOW_FUEL" in warnings:
        sit = f"LOW FUEL {fuel_kg:.0f} kg ({dv_est:.0f} m/s) · Conserve burn"
    elif ship.docking.latched and ship.docking.berth:
        sit = f"DOCKED at {humanize_id(ship.docking.berth.id)} · Systems safe"
    else:
        sit = f"NOMINAL · Fuel {int(round(fuel_frac * 100.0))}% ({dv_est:.0f} m/s) · {temp_k:.0f} K"

    out: dict[str, Any] = {
        "step": step[:68],
        "sit": sit[:74],
    }
    if warnings:
        out["warn"] = warnings[:4]
    if dl_rem_s is not None:
        out["dl_s"] = dl_rem_s
    if chk and len(chk) > 1:
        out["chk"] = chk
    return out
