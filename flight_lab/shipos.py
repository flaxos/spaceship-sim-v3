"""ShipOS command parser, deterministic phrase-to-plan compiler, and status formatter."""
import re
import shlex

HELP_TEXT = (
    "ShipOS commands: help | status | alerts | ack <all|id> | say <msg> | plan <phrase> | ask <phrase> | confirm | cancel | "
    "ship <id> | claim <seat> | release <seat> | arm | cut | sas <on|off> | flip | flipburn [sec|mark] | prograde | heading <hdg> [pitch] [roll] | "
    "align [target] | orbit [body] | plot <target|x,y,z> [thr_pct] [rendezvous|flyby|orbit|dock] | addwpt <x,y,z> | avoid | clearwpt | exec | clearplot | "
    "hold | killvel | goto <target> | abort | fire | dock | undock | tether <attach|detach|reel|payout|hold> [id] | deliver | "
    "standby <manual|thermal|combat|silent|limp> | cruise <1|4|8> | service <refuel|coolant|repair|rearm|transfer|abort_transfer> | loadout <preset> | "
    "berth <id> | contract <id> | theater | jump <sector> | save | power <0..100> | split <d> <r> <c> <s> <p> | coolant <balanced|drive|purge> | "
    "radiator <deploy|retract> | bank <a|b> <isolate|restore|reset> | breaker <hud|drive|sensors|optics> <trip|reset> | patch <subsys> | "
    "shutter <open|close|toggle> | camwall <fwd|aft|dock|synth> | "
    "vent <deck|all> | pressurize <deck|all> | hatch <deck|all> <seal|open> | dc <deck|none> | juice | "
    "overdrive <on|off> | sensor <passive|active> | ping | targetsub <auto|drive_a|drive_b|reactor|radiators|sensors|pd_turret|rcs_quad|optics_cam> | "
    "pdc <hold|intercept|strafe|both> | pdcburst [target] | pdcprio <salvo|clear> | lock <target> | unlock | salvo [1..4] [target] | "
    "jammer <on|off> | iff <dark|merchant|coalition|custom> [code] | "
    "policy <mode> [target] | wingman <ship> <escort|dock|manual> [target] | torpedo [target] | rocket | missile [target] | ordnance [target] | chaff | "
    "alert <green|yellow|red> | dcprio <deck|none> | hail <target> <msg> | override <engineering|ops> <on|off> | "
    "watch <seat> <on|off> [conservative|aggressive|stealth] | c2 <ship> <waypoint|hold|flank|target|tot> <x,y,z|target_id> [tot_s] | c2 <accept|override> <id> | "
    "pin <threat|waypoint|brake|rendezvous> <target|x,y,z> [label] | unpin <id|all> | "
    "hud <on|reset> | shakedown <skip|replay|cal|mode> [cadet|qualified|veteran] | tactical [serial choice]"
)


def parse_line(line):
    """Parse a bounded ShipOS line -> (kind, params, required_seat) or raise ValueError."""
    if not isinstance(line, str) or len(line) > 256:
        raise ValueError("invalid_shipos_length")
    try:
        tokens = shlex.split(line.strip())
    except ValueError as err:
        raise ValueError("invalid_shipos_syntax") from err
    if not tokens:
        raise ValueError("empty_shipos_command")
    cmd = tokens[0].lower()
    args = tokens[1:]

    if cmd == "help" and not args:
        return ("help", {}, None)
    if cmd == "status" and not args:
        return ("status", {}, None)
    if cmd == "tactical":
        if not args:
            return ("tactical_status", {}, None)
        if len(args) != 2 or not args[0].isascii() or not args[0].isdigit() or len(args[0]) > 15:
            raise ValueError("usage_tactical_serial_choice")
        return ("tactical", {"serial": int(args[0]), "action": args[1].lower()}, None)
    if cmd == "alerts" and not args:
        return ("alerts", {}, None)
    if cmd == "ack" and len(args) == 1:
        return ("ack", {"target": args[0]}, None)
    if cmd in ("claim", "release", "switch") and len(args) == 1:
        kind = "switch_seat" if cmd == "switch" else cmd
        return (kind, {"seat": args[0].lower()}, None)
    if cmd == "ship" and len(args) == 1:
        return ("select_ship", {"ship_id": args[0]}, None)
    if cmd == "arm" and not args:
        return ("arm_neutral", {}, "helm")
    if cmd == "cut" and not args:
        return ("cut", {}, "helm")
    if cmd == "hold" and not args:
        return ("assist", {"mode": "HOLD_ATTITUDE", "target_id": None}, "helm")
    if cmd == "flip" and not args:
        return ("assist", {"mode": "FLIP_RETROGRADE", "target_id": None}, "helm")
    if cmd in ("flipburn", "hardflip") and len(args) <= 1:
        cd_s = 0.0
        if len(args) == 1:
            tok = args[0].lower()
            if tok in ("mark", "now", "execute"):
                cd_s = 0.0
            else:
                try:
                    cd_s = float(tok)
                except ValueError as err:
                    raise ValueError("invalid_shipos_args") from err
                if not 0.0 <= cd_s <= 30.0:
                    raise ValueError("invalid_shipos_args")
        params_fb = {"mode": "HARD_FLIP_BURN", "target_id": None}
        if cd_s > 0.0:
            params_fb["countdown_s"] = cd_s
        return ("assist", params_fb, "helm")
    if cmd == "prograde" and not args:
        return ("assist", {"mode": "ALIGN_PROGRADE", "target_id": None}, "helm")
    if cmd == "heading" and 1 <= len(args) <= 3:
        try:
            hdg = float(args[0]) % 360.0
            pit = float(args[1]) if len(args) >= 2 else 0.0
            rol = float(args[2]) if len(args) >= 3 else 0.0
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        if not -90.0 <= pit <= 90.0 or not -180.0 <= rol <= 180.0:
            raise ValueError("invalid_shipos_args")
        return ("set_heading", {"heading_deg": hdg, "pitch_deg": pit, "roll_deg": rol}, "helm")
    if cmd == "plot" and 1 <= len(args) <= 3:
        dest, tid = None, args[0]
        if "," in args[0]:
            parts = args[0].split(",")
            if len(parts) != 3:
                raise ValueError("invalid_shipos_args")
            try:
                dest = [float(p) for p in parts]
            except ValueError as err:
                raise ValueError("invalid_shipos_args") from err
            tid = None
        max_thr = 1.0
        arr_mode = "RENDEZVOUS"
        for a in args[1:]:
            up = a.upper()
            if up in ("RENDEZVOUS", "FLYBY", "ORBIT", "DOCK"):
                arr_mode = up
            else:
                try:
                    pct = float(a)
                except ValueError as err:
                    raise ValueError("invalid_shipos_args") from err
                if not 10.0 <= pct <= 100.0:
                    raise ValueError("invalid_shipos_args")
                max_thr = pct / 100.0
        return ("plot_course", {"destination": dest, "target_id": tid, "max_throttle": max_thr, "arrival_mode": arr_mode, "execute": False}, "helm")
    if cmd == "exec" and not args:
        return ("plot_course_exec", {}, "helm")
    if cmd == "clearplot" and not args:
        return ("plot_course", {"destination": None, "target_id": None, "max_throttle": 1.0, "arrival_mode": "RENDEZVOUS", "execute": False}, "helm")
    if cmd == "addwpt" and len(args) == 1 and "," in args[0]:
        parts = args[0].split(",")
        if len(parts) != 3:
            raise ValueError("invalid_shipos_args")
        try:
            wpt = [float(p) for p in parts]
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        return ("plot_course_addwpt", {"waypoint": wpt}, "helm")
    if cmd == "avoid" and not args:
        return ("plot_course_avoid", {}, "helm")
    if cmd == "clearwpt" and not args:
        return ("plot_course_clearwpt", {}, "helm")
    if cmd == "align" and len(args) <= 1:
        return ("assist", {"mode": "ALIGN_TARGET", "target_id": args[0] if args else None}, "helm")
    if cmd == "orbit" and len(args) <= 1:
        return ("assist", {"mode": "ORBIT_HOLD", "target_id": args[0] if args else None}, "helm")
    if cmd == "fire" and not args:
        return ("fire", {}, "helm")
    if cmd == "cruise" and len(args) == 1:
        try:
            rate = int(args[0])
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        if rate not in (1, 4, 8):
            raise ValueError("invalid_shipos_args")
        return ("cruise_skip", {"rate": rate}, "helm")
    if cmd == "service" and len(args) >= 1:
        act = args[0].lower()
        if act == "transfer" and len(args) in (3, 4):
            tgt_ship = args[1]
            res_name = args[2].lower()
            if res_name not in ("main_fuel", "rcs", "coolant", "rail", "torp", "spare"):
                raise ValueError("invalid_shipos_args")
            p = {"target_ship": tgt_ship, "resource": res_name}
            if len(args) == 4:
                try:
                    amt = float(args[3])
                except ValueError as err:
                    raise ValueError("invalid_shipos_args") from err
                if amt <= 0.0:
                    raise ValueError("invalid_shipos_args")
                p["amount"] = amt
            return ("service", {"action": "transfer", "params": p}, "engineering")
        if act == "abort_transfer" and len(args) == 1:
            return ("service", {"action": "abort_transfer", "params": {}}, "engineering")
        if len(args) == 1 and act in ("refuel", "coolant", "repair", "rearm"):
            return ("service", {"action": act, "params": {}}, "engineering")
        raise ValueError("invalid_shipos_args")
    if cmd == "berth" and len(args) == 1:
        return ("select_berth", {"berth_id": args[0]}, "helm")
    if cmd == "contract" and len(args) == 1:
        return ("contract", {"contract_id": args[0]}, "helm")
    if cmd == "theater" and not args:
        return ("theater", {}, None)
    if cmd == "jump" and len(args) == 1:
        return ("theater_jump", {"sector_id": args[0].lower()}, "helm")
    if cmd == "loadout" and len(args) == 1:
        return ("loadout", {"loadout_id": args[0].lower()}, "engineering")
    if cmd == "save" and not args:
        return ("sector_save", {}, None)
    if cmd == "killvel" and not args:
        return ("assist", {"mode": "KILL_VELOCITY", "target_id": None}, "helm")
    if cmd == "goto" and len(args) == 1:
        return ("assist", {"mode": "GOTO_TARGET", "target_id": args[0]}, "helm")
    if cmd == "dockalign" and len(args) <= 1:
        return ("assist", {"mode": "DOCK_ALIGN", "target_id": args[0] if args else "berth_alpha"}, "helm")
    if cmd == "abort" and not args:
        return ("abort_assist", {}, "helm")
    if cmd == "dock" and not args:
        return ("dock_latch", {}, "helm")
    if cmd == "undock" and not args:
        return ("undock", {}, "helm")
    if cmd == "power" and len(args) == 1:
        try:
            pct = float(args[0])
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        if not 0.0 <= pct <= 100.0:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "reactor_cap", "params": {"fraction": pct / 100.0}}, "engineering")
    if cmd == "split" and len(args) == 5:
        try:
            vals = [float(a) for a in args]
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        keys = ("drive", "rcs", "coolant", "sensors", "pd")
        return ("engineering", {"action": "bus_split", "params": dict(zip(keys, vals))}, "engineering")
    if cmd == "coolant" and len(args) == 1:
        mode = {"balanced": "BALANCED", "drive": "DRIVE_PRIORITY", "purge": "COOL_PURGE"}.get(args[0].lower())
        if mode is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "radiator_mode", "params": {"mode": mode}}, "engineering")
    if cmd == "bank" and len(args) == 2:
        return ("engineering", {"action": "bank_state", "params": {"bank": args[0].lower(), "state": args[1].lower()}}, "engineering")
    if cmd == "breaker" and len(args) == 2:
        return ("engineering", {"action": "breaker", "params": {"target": args[0].lower(), "state": args[1].lower()}}, "engineering")
    if cmd in ("shutter", "shutters") and len(args) == 1:
        sub_s = args[0].lower()
        if sub_s in ("close", "closed", "down", "battle", "on"):
            return ("engineering", {"action": "bridge_shutter", "params": {"closed": True}}, None)
        if sub_s in ("open", "up", "off"):
            return ("engineering", {"action": "bridge_shutter", "params": {"closed": False}}, None)
        if sub_s == "toggle":
            return ("engineering", {"action": "bridge_shutter", "params": {"closed": None}}, None)
        raise ValueError("invalid_shipos_args")
    if cmd in ("camwall", "wall", "cam") and len(args) == 1:
        sub_m = args[0].lower()
        if sub_m not in ("fwd", "forward", "optical", "fwd_optical", "aft", "retro", "aft_retro", "dock", "dock_cam", "synth", "wire", "synthetic", "synthetic_wire"):
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "cam_wall_mode", "params": {"mode": sub_m}}, None)
    if cmd == "pin" and len(args) >= 2:
        pkind = args[0].upper()
        if pkind not in ("THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS"):
            raise ValueError("invalid_shipos_args")
        raw_loc = args[1]
        pos_m, tid = None, None
        if "," in raw_loc:
            parts = raw_loc.split(",")
            if len(parts) != 3:
                raise ValueError("invalid_shipos_args")
            try:
                pos_m = [float(p) for p in parts]
            except ValueError as err:
                raise ValueError("invalid_shipos_args") from err
        else:
            tid = raw_loc
        lbl = " ".join(args[2:]).strip()[:24] if len(args) > 2 else None
        return ("cic_pin", {"action": "add", "kind": pkind, "target_id": tid, "position_m": pos_m, "label": lbl}, None)
    if cmd == "unpin" and len(args) == 1:
        if args[0].lower() in ("all", "clear"):
            return ("cic_pin", {"action": "clear"}, None)
        return ("cic_pin", {"action": "remove", "pin_id": args[0]}, None)
    if cmd == "hud" and len(args) == 1 and args[0].lower() in ("on", "reset"):
        return ("shakedown", {"action": "hud_reset", "mode": None}, None)
    if cmd == "shakedown" and 1 <= len(args) <= 2:
        sub_c = args[0].lower()
        if sub_c == "skip" and len(args) == 1:
            return ("shakedown", {"action": "skip_gate", "mode": None}, None)
        if sub_c == "replay" and len(args) == 1:
            return ("shakedown", {"action": "replay_gate", "mode": None}, None)
        if sub_c == "cal" and len(args) == 1:
            return ("shakedown", {"action": "ack_cal", "mode": None}, None)
        if sub_c == "mode" and len(args) == 2 and args[1].upper() in ("CADET", "QUALIFIED", "VETERAN"):
            return ("shakedown", {"action": "set_mode", "mode": args[1].upper()}, None)
        raise ValueError("invalid_shipos_args")
    if cmd == "overdrive" and len(args) == 1:
        val = {"on": True, "off": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "overdrive", "params": {"enabled": val}}, "engineering")
    if cmd == "sas" and len(args) == 1:
        val = {"on": True, "off": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("sas", {"enabled": val}, "helm")
    if cmd == "tether" and len(args) in (1, 2):
        act = args[0].lower()
        if act not in ("attach", "detach", "reel", "payout", "hold"):
            raise ValueError("invalid_shipos_args")
        return ("tether", {"action": act, "target_id": args[1] if len(args) == 2 else None}, "helm")
    if cmd == "deliver" and not args:
        return ("ops", {"action": "deliver_salvage", "params": {}}, "ops")
    if cmd == "radiator" and len(args) == 1:
        val = {"deploy": True, "retract": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "radiator_deploy", "params": {"deployed": val}}, "engineering")
    if cmd in ("chaff", "flare", "cm") and not args:
        return ("ops", {"action": "launch_countermeasure", "params": {}}, "ops")
    if cmd in ("torpedo", "torp") and len(args) <= 1:
        return ("ops", {"action": "launch_torpedo", "params": {"target_id": args[0] if args else None}}, "ops")
    if cmd in ("rocket", "missile", "ordnance") and len(args) <= 1:
        return ("ops", {"action": "launch_ordnance", "params": {"target_id": args[0] if args else None}}, "ops")
    if cmd in ("lock", "designate") and len(args) <= 1:
        return ("ops", {"action": "designate", "params": {"target_id": args[0] if args else None}}, "ops")
    if cmd == "unlock" and not args:
        return ("ops", {"action": "designate", "params": {"target_id": None}}, "ops")
    if cmd == "salvo" and len(args) <= 2:
        cnt = 2
        tid = None
        if len(args) == 1:
            if args[0].isdigit():
                cnt = int(args[0])
            else:
                tid = args[0]
        elif len(args) == 2:
            if not args[0].isdigit():
                raise ValueError("invalid_shipos_args")
            cnt = int(args[0])
            tid = args[1]
        if not 1 <= cnt <= 4:
            raise ValueError("invalid_shipos_args")
        return ("ops", {"action": "launch_salvo", "params": {"count": cnt, "target_id": tid}}, "ops")
    if cmd in ("pdcburst", "flak") and len(args) <= 1:
        return ("ops", {"action": "pdc_burst", "params": {"target_id": args[0] if args else None}}, "ops")
    if cmd == "pdcprio" and len(args) == 1:
        val = None if args[0].lower() in ("none", "clear", "auto") else args[0]
        return ("ops", {"action": "pdc_priority", "params": {"target_id": val}}, "ops")
    if cmd == "patch" and len(args) == 1:
        return ("engineering", {"action": "field_patch", "params": {"target": args[0].lower()}}, "engineering")
    if cmd in ("vent", "depressurize") and len(args) == 1:
        return ("engineering", {"action": "vent_comp", "params": {"target": args[0].lower(), "vent": True}}, "engineering")
    if cmd in ("pressurize", "press", "repressurize") and len(args) == 1:
        return ("engineering", {"action": "vent_comp", "params": {"target": args[0].lower(), "vent": False}}, "engineering")
    if cmd == "hatch" and len(args) == 2:
        sealed = {"seal": True, "close": True, "lock": True, "open": False, "unseal": False}.get(args[1].lower())
        if sealed is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "hatch_seal", "params": {"target": args[0].lower(), "sealed": sealed}}, "engineering")
    if cmd == "dc" and len(args) == 1:
        return ("engineering", {"action": "dc_send", "params": {"target": args[0].lower()}}, "engineering")
    if cmd == "juice" and not args:
        return ("engineering", {"action": "inject_juice", "params": {}}, None)
    if cmd == "wingman" and len(args) in (2, 3):
        return ("ops", {"action": "fleet_order", "params": {"ship_id": args[0], "order": args[1].upper(), "target_id": args[2] if len(args) == 3 else None}}, "ops")
    if cmd == "say" and args:
        raw_tail = line.strip()[len(tokens[0]):].strip()
        if not raw_tail or len(raw_tail) > 160:
            raise ValueError("invalid_chat_length")
        return ("chat", {"text": raw_tail}, None)
    if cmd == "standby" and len(args) == 1:
        mapping = {
            "manual": "MANUAL", "off": "MANUAL",
            "thermal": "THERMAL_SAFE", "thermal_safe": "THERMAL_SAFE",
            "combat": "COMBAT_POWER", "combat_power": "COMBAT_POWER",
            "silent": "SILENT_SOAK", "silent_soak": "SILENT_SOAK",
            "limp": "SAFE_LIMP", "safe_limp": "SAFE_LIMP",
        }
        pol = mapping.get(args[0].lower())
        if pol is None:
            raise ValueError("invalid_shipos_args")
        return ("eng_policy", {"policy": pol}, None)
    if cmd in ("plan", "ask") and args:
        raw_tail = line.strip()[len(tokens[0]):].strip()
        return ("phrase_draft", {"line": raw_tail, "use_nl": (cmd == "ask")}, None)
    if cmd == "confirm" and not args:
        return ("phrase_confirm", {"accept": True}, None)
    if cmd == "cancel" and not args:
        return ("phrase_confirm", {"accept": False}, None)
    if cmd == "sensor" and len(args) == 1:
        mode = args[0].upper()
        if mode not in ("PASSIVE", "ACTIVE"):
            raise ValueError("invalid_shipos_args")
        return ("ops", {"action": "sensor_mode", "params": {"mode": mode}}, "ops")
    if cmd == "ping" and not args:
        return ("ops", {"action": "sensor_ping", "params": {}}, "ops")
    if cmd == "targetsub" and len(args) == 1:
        sub = args[0].lower()
        return ("ops", {"action": "target_subsystem", "params": {"subsystem": sub}}, "ops")
    if cmd == "policy" and len(args) in (1, 2):
        return ("ops", {"action": "set_policy", "params": {"policy": args[0].upper(), "target_id": args[1] if len(args) == 2 else None}}, "ops")
    if cmd == "pdc" and len(args) == 1:
        mode = args[0].upper()
        if mode not in ("HOLD", "INTERCEPT", "STRAFE", "BOTH"):
            raise ValueError("invalid_shipos_args")
        return ("ops", {"action": "set_pdc_mode", "params": {"mode": mode}}, "ops")
    if cmd == "jammer" and len(args) == 1:
        val = {"on": True, "off": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("ops", {"action": "set_jammer", "params": {"enabled": val}}, "ops")
    if cmd == "iff" and len(args) in (1, 2):
        mode = args[0].upper()
        if mode not in ("DARK", "MERCHANT", "COALITION", "CUSTOM"):
            raise ValueError("invalid_shipos_args")
        p = {"mode": mode}
        if len(args) == 2:
            p["code"] = args[1]
        return ("ops", {"action": "set_iff", "params": p}, "ops")
    if cmd == "alert" and len(args) == 1:
        cond = args[0].upper()
        if cond not in ("GREEN", "YELLOW", "RED"):
            raise ValueError("invalid_shipos_args")
        return ("command", {"action": "battle_stations", "params": {"condition": cond}}, "command")
    if cmd == "dcprio" and len(args) == 1:
        return ("command", {"action": "dc_priority", "params": {"deck": None if args[0].lower() in ("none", "clear") else args[0].lower()}}, "command")
    if cmd == "hail" and len(args) >= 2:
        msg_txt = " ".join(args[1:])[:140]
        return ("command", {"action": "hail", "params": {"target_id": args[0], "text": msg_txt}}, "command")
    if cmd == "override" and len(args) == 2:
        t_seat = args[0].lower()
        val = {"on": True, "off": False}.get(args[1].lower())
        if t_seat not in ("engineering", "ops") or val is None:
            raise ValueError("invalid_shipos_args")
        return ("command", {"action": "override_delegate", "params": {"seat": t_seat, "enabled": val}}, "command")
    if cmd == "watch" and len(args) in (2, 3):
        w_seat = args[0].lower()
        val = {"on": True, "off": False}.get(args[1].lower())
        doc = args[2].upper() if len(args) == 3 else "CONSERVATIVE"
        if w_seat not in ("helm", "engineering", "ops", "command") or val is None or doc not in ("CONSERVATIVE", "AGGRESSIVE", "STEALTH"):
            raise ValueError("invalid_shipos_args")
        return ("watch_officer", {"seat": w_seat, "enabled": val, "doctrine": doc}, None)
    if cmd == "c2" and len(args) == 2 and args[0].lower() in ("accept", "override"):
        return ("c2_response", {"order_id": args[1], "decision": args[0].upper()}, None)
    if cmd == "c2" and len(args) in (3, 4):
        tgt_ship = args[0]
        raw_kind = args[1].lower()
        kind_map = {
            "waypoint": "WAYPOINT", "wpt": "WAYPOINT",
            "hold": "HOLD_ELLIPSE", "hold_ellipse": "HOLD_ELLIPSE",
            "flank": "FLANK_ARC", "flank_arc": "FLANK_ARC",
            "target": "TARGET_PRIORITY", "target_priority": "TARGET_PRIORITY",
            "tot": "TOT_SALVO", "tot_salvo": "TOT_SALVO",
        }
        ckind = kind_map.get(raw_kind)
        if not ckind:
            raise ValueError("invalid_shipos_args")
        payload = {"target_ship": tgt_ship, "kind": ckind}
        if "," in args[2]:
            parts = args[2].split(",")
            if len(parts) != 3:
                raise ValueError("invalid_shipos_args")
            try:
                payload["position_m"] = [float(p) for p in parts]
            except ValueError as err:
                raise ValueError("invalid_shipos_args") from err
        else:
            payload["target_id"] = args[2]
        if len(args) == 4:
            try:
                val = float(args[3])
            except ValueError as err:
                raise ValueError("invalid_shipos_args") from err
            if ckind == "TOT_SALVO":
                payload["tot_s"] = val
            else:
                payload["radius_m"] = val
        return ("c2_order", payload, None)
    if cmd in ("hail_reply", "reply"):
        if len(args) == 1:
            return ("hail_reply", {"hail_id": "ACTIVE", "choice": args[0]}, None)
        if len(args) == 2:
            return ("hail_reply", {"hail_id": args[0], "choice": args[1]}, None)
        raise ValueError("invalid_shipos_args")
    raise ValueError("unknown_shipos_command")


def parse_phrase(line):
    """Deterministically compile natural bridge phrasing into structured draft actions."""
    if not isinstance(line, str) or not line.strip() or len(line) > 256:
        raise ValueError("invalid_phrase_length")
    protected = re.sub(r"\bflip\s+and\s+burn\b", "flip & burn", line.strip(), flags=re.IGNORECASE)
    clauses = [c.strip() for c in re.split(r"(?:\band\b|\bthen\b|[,;])+", protected, flags=re.IGNORECASE) if c.strip()]
    actions = []
    for clause in clauses:
        low = clause.lower().strip()
        matched = False

        # Engineering & thermal phrases
        m = re.search(r"(?:cap|set|limit)?\s*(?:power|drive|reactor)\s*(?:at|to)?\s*(\d+(?:\.\d+)?)\s*%?", low)
        if m:
            pct = float(m.group(1))
            if not 0.0 <= pct <= 100.0:
                raise ValueError("invalid_phrase_power")
            actions.append({
                "kind": "engineering",
                "action": "reactor_cap",
                "params": {"fraction": pct / 100.0},
                "required_seat": "engineering",
                "summary": f"Reactor cap {pct:.0f}%",
            })
            matched = True
        if any(k in low for k in ("purge cool", "coolant purge", "max cool", "purge")):
            actions.append({
                "kind": "engineering",
                "action": "radiator_mode",
                "params": {"mode": "COOL_PURGE"},
                "required_seat": "engineering",
                "summary": "Coolant -> COOL_PURGE",
            })
            matched = True
        elif "balanced cool" in low:
            actions.append({
                "kind": "engineering",
                "action": "radiator_mode",
                "params": {"mode": "BALANCED"},
                "required_seat": "engineering",
                "summary": "Coolant -> BALANCED",
            })
            matched = True
        if any(k in low for k in ("retract rad", "hide rad", "stealth cool", "go dark")):
            actions.append({
                "kind": "engineering",
                "action": "radiator_deploy",
                "params": {"deployed": False},
                "required_seat": "engineering",
                "summary": "Retract radiators (IR stealth)",
            })
            matched = True
        elif any(k in low for k in ("deploy rad", "extend rad", "vent heat", "open rad")):
            actions.append({
                "kind": "engineering",
                "action": "radiator_deploy",
                "params": {"deployed": True},
                "required_seat": "engineering",
                "summary": "Deploy radiators",
            })
            matched = True
        for key, pol in (("thermal safe", "THERMAL_SAFE"), ("combat power", "COMBAT_POWER"), ("silent soak", "SILENT_SOAK"), ("safe limp", "SAFE_LIMP")):
            if key in low:
                actions.append({
                    "kind": "eng_policy",
                    "params": {"policy": pol},
                    "required_seat": None,
                    "summary": f"Engineering standby -> {pol}",
                })
                matched = True
        m_pat = re.search(r"(?:field\s+patch|field\s+repair|patch)\s+(drive_a|drive_b|reactor|radiators|sensors|pd_turret|rcs_quad)", low)
        if m_pat:
            sub_k = m_pat.group(1)
            actions.append({
                "kind": "engineering",
                "action": "field_patch",
                "params": {"target": sub_k},
                "required_seat": "engineering",
                "summary": f"Field patch {sub_k}",
            })
            matched = True
        m_vent = re.search(r"(?:vent|depressurize)\s+(bridge|ops_deck|magazine|engineering|drive_bay|cargo_bay|all|ship|decks)", low)
        if m_vent or any(k in low for k in ("combat vacuum", "vent all", "depressurize ship")):
            tgt = m_vent.group(1) if m_vent else "all"
            if tgt in ("ship", "decks"):
                tgt = "all"
            actions.append({
                "kind": "engineering",
                "action": "vent_comp",
                "params": {"target": tgt, "vent": True},
                "required_seat": "engineering",
                "summary": f"Vent {tgt.upper()} to vacuum",
            })
            matched = True
        m_press = re.search(r"(?:repressurize|pressurize|press)\s+(bridge|ops_deck|magazine|engineering|drive_bay|cargo_bay|all|ship|decks)", low)
        if m_press:
            tgt = "all" if m_press.group(1) in ("ship", "decks") else m_press.group(1)
            actions.append({
                "kind": "engineering",
                "action": "vent_comp",
                "params": {"target": tgt, "vent": False},
                "required_seat": "engineering",
                "summary": f"Pressurize {tgt.upper()}",
            })
            matched = True
        m_hatch = re.search(r"(seal|close|open|unseal)\s+(bridge|ops_deck|magazine|engineering|drive_bay|cargo_bay|all)\s*(?:hatch|bulkhead)?", low)
        if m_hatch:
            sealed = m_hatch.group(1) in ("seal", "close")
            tgt = m_hatch.group(2)
            actions.append({
                "kind": "engineering",
                "action": "hatch_seal",
                "params": {"target": tgt, "sealed": sealed},
                "required_seat": "engineering",
                "summary": f"{'Seal' if sealed else 'Open'} {tgt} hatch",
            })
            matched = True
        m_dc = re.search(r"(?:send\s+dc|dc\s+team|dc)\s+(?:to\s+)?(bridge|ops_deck|magazine|engineering|drive_bay|cargo_bay|none)", low)
        if m_dc:
            tgt = m_dc.group(1)
            actions.append({
                "kind": "engineering",
                "action": "dc_send",
                "params": {"target": tgt},
                "required_seat": "engineering",
                "summary": f"DC team -> {tgt.upper()}",
            })
            matched = True
        if any(k in low for k in ("inject juice", "the juice", "high-g juice", "high g juice")) or re.search(r"\bjuice\b", low):
            actions.append({
                "kind": "engineering",
                "action": "inject_juice",
                "params": {},
                "required_seat": None,
                "summary": "Inject G-Juice",
            })
            matched = True

        # Ops tactical & sensor phrases
        if any(k in low for k in ("go silent", "silent coast", "run silent")):
            actions.append({
                "kind": "ops",
                "action": "set_policy",
                "params": {"policy": "SILENT_COAST"},
                "required_seat": "ops",
                "summary": "Ops policy -> SILENT_COAST",
            })
            matched = True
        elif any(k in low for k in ("defend us", "defend point", "point defense", "shoot incoming")):
            actions.append({
                "kind": "ops",
                "action": "set_policy",
                "params": {"policy": "DEFEND_POINT"},
                "required_seat": "ops",
                "summary": "Ops policy -> DEFEND_POINT",
            })
            matched = True
        elif "evade" in low:
            actions.append({
                "kind": "ops",
                "action": "set_policy",
                "params": {"policy": "EVADE_INCOMING"},
                "required_seat": "ops",
                "summary": "Ops policy -> EVADE_INCOMING",
            })
            matched = True
        m_eng = re.search(r"engage\s+([a-z0-9_]+)", low)
        if m_eng:
            tid = m_eng.group(1)
            actions.append({
                "kind": "ops",
                "action": "set_policy",
                "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": tid},
                "required_seat": "ops",
                "summary": f"Engage authorized target {tid}",
            })
            matched = True
        if any(k in low for k in ("active sensor", "active radar", "ping")):
            actions.append({
                "kind": "ops",
                "action": "sensor_mode",
                "params": {"mode": "ACTIVE"},
                "required_seat": "ops",
                "summary": "Sensors -> ACTIVE",
            })
            matched = True
        elif any(k in low for k in ("passive sensor", "sensors passive")):
            actions.append({
                "kind": "ops",
                "action": "sensor_mode",
                "params": {"mode": "PASSIVE"},
                "required_seat": "ops",
                "summary": "Sensors -> PASSIVE",
            })
            matched = True
        if any(k in low for k in ("chaff", "flare", "countermeasure")):
            actions.append({
                "kind": "ops",
                "action": "launch_countermeasure",
                "params": {},
                "required_seat": "ops",
                "summary": "Launch countermeasure",
            })
            matched = True
        m_lock = re.search(r"(?:lock\s+on(?:\s+to)?|designate|target\s+lock)\s+([a-z0-9_]+)", low)
        if m_lock:
            tid = m_lock.group(1)
            actions.append({
                "kind": "ops",
                "action": "designate",
                "params": {"target_id": tid},
                "required_seat": "ops",
                "summary": f"Designate lock -> {tid}",
            })
            matched = True
        if any(k in low for k in ("pdc burst", "fire pdc", "flak burst")):
            actions.append({
                "kind": "ops",
                "action": "pdc_burst",
                "params": {},
                "required_seat": "ops",
                "summary": "Fire manual 40mm PDC burst",
            })
            matched = True
        m_salvo = re.search(r"(?:ripple\s+salvo|launch\s+salvo|fire\s+salvo|salvo)\s*(?:x?([1-4]))?(?:\s*(?:at|on)?\s*([a-z0-9_]+))?", low)
        if m_salvo and "salvo" in low:
            cnt = int(m_salvo.group(1)) if m_salvo.group(1) else 2
            tid = m_salvo.group(2) if m_salvo.group(2) not in (None, "at", "on", "now") else None
            actions.append({
                "kind": "ops",
                "action": "launch_salvo",
                "params": {"count": cnt, "target_id": tid},
                "required_seat": "ops",
                "summary": f"Launch ripple salvo x{cnt}{' -> ' + tid if tid else ''}",
            })
            matched = True
        if any(k in low for k in ("torpedo", "launch torp", "fire torp")):
            m_trp = re.search(r"(?:torpedo|torp)\s*(?:at|on)?\s*([a-z0-9_]+)?", low)
            tid = m_trp.group(1) if m_trp and m_trp.group(1) not in (None, "at", "on", "now") else None
            actions.append({
                "kind": "ops",
                "action": "launch_torpedo",
                "params": {"target_id": tid},
                "required_seat": "ops",
                "summary": f"Launch torpedo{' -> ' + tid if tid else ''}",
            })
            matched = True
        elif any(k in low for k in ("rocket", "launch missile", "fire missile", "launch ordnance", "fire ordnance")):
            m_ord = re.search(r"(?:rocket|missile|ordnance)\s*(?:at|on)?\s*([a-z0-9_]+)?", low)
            tid = m_ord.group(1) if m_ord and m_ord.group(1) not in (None, "at", "on", "now") else None
            actions.append({
                "kind": "ops",
                "action": "launch_ordnance",
                "params": {"target_id": tid},
                "required_seat": "ops",
                "summary": f"Launch ordnance{' -> ' + tid if tid else ''}",
            })
            matched = True
        m_pdc = re.search(r"pdc\s+(hold|intercept|strafe|both)", low)
        if m_pdc:
            pm = m_pdc.group(1).upper()
            actions.append({
                "kind": "ops",
                "action": "set_pdc_mode",
                "params": {"mode": pm},
                "required_seat": "ops",
                "summary": f"PDC -> {pm}",
            })
            matched = True
        if any(k in low for k in ("jammer on", "enable jammer", "start jamming", "ecm on")):
            actions.append({
                "kind": "ops",
                "action": "set_jammer",
                "params": {"enabled": True},
                "required_seat": "ops",
                "summary": "EM/IR Jammer -> ON",
            })
            matched = True
        elif any(k in low for k in ("jammer off", "disable jammer", "stop jamming", "ecm off")):
            actions.append({
                "kind": "ops",
                "action": "set_jammer",
                "params": {"enabled": False},
                "required_seat": "ops",
                "summary": "EM/IR Jammer -> OFF",
            })
            matched = True
        m_iff = re.search(r"(?:iff|spoof|transponder)\s+(?:as\s+|to\s+)?(dark|merchant|coalition|custom)", low)
        if m_iff:
            im = m_iff.group(1).upper()
            actions.append({
                "kind": "ops",
                "action": "set_iff",
                "params": {"mode": im},
                "required_seat": "ops",
                "summary": f"IFF -> {im}",
            })
            matched = True
            matched = True

        # Helm flight & docking phrases
        m_goto = re.search(r"(?:go\s+to|goto|fly\s+to|intercept)\s+([a-z0-9_]+)", low)
        if m_goto:
            tid = m_goto.group(1)
            actions.append({
                "kind": "assist",
                "params": {"mode": "GOTO_TARGET", "target_id": tid},
                "required_seat": "helm",
                "summary": f"Assist GOTO {tid}",
            })
            matched = True
        elif any(k in low for k in ("all stop", "cut thrust", "emergency stop", "hard cut")):
            actions.append({"kind": "cut", "params": {}, "required_seat": "helm", "summary": "Hard CUT thrust"})
            matched = True
        elif any(k in low for k in ("hard flip", "flip and burn", "flip & burn", "brace for flip", "combat flip", "on my mark")):
            m_cd = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|second|seconds)?", low)
            cd_s = float(m_cd.group(1)) if (m_cd and any(w in low for w in ("brace", "arm", "in ", "count"))) else 0.0
            cd_s = max(0.0, min(30.0, cd_s))
            p_fb = {"mode": "HARD_FLIP_BURN", "target_id": None}
            if cd_s > 0.0:
                p_fb["countdown_s"] = cd_s
            actions.append({
                "kind": "assist",
                "params": p_fb,
                "required_seat": "helm",
                "summary": f"Hard flip & burn ({cd_s:.1f}s brace)" if cd_s > 0.0 else "Hard flip & burn (MARK)",
            })
            matched = True
        elif any(k in low for k in ("flip retrograde", "retrograde flip", "flip nose", "flip around")) or low == "flip":
            actions.append({"kind": "assist", "params": {"mode": "FLIP_RETROGRADE", "target_id": None}, "required_seat": "helm", "summary": "RCS flip retrograde"})
            matched = True
        elif any(k in low for k in ("dock align", "rendezvous", "align berth")):
            m_da = re.search(r"(?:dock\s*align|rendezvous|align\s*berth)\s*(?:at|to|with)?\s*([a-z0-9_]+)?", low)
            tid = m_da.group(1) if m_da and m_da.group(1) not in (None, "at", "to", "with") else None
            actions.append({"kind": "assist", "params": {"mode": "DOCK_ALIGN", "target_id": tid}, "required_seat": "helm", "summary": f"Assist DOCK_ALIGN{' ' + tid if tid else ''}"})
            matched = True
        elif re.search(r"(?:align|point\s+nose|nose\s+on|aim)\s*(?:at|on|to)?\s*([a-z0-9_]+)?", low) and any(w in low for w in ("align", "point nose", "nose on", "aim")):
            m_al = re.search(r"(?:align|point\s+nose|nose\s+on|aim(?:\s+at|\s+on|\s+to)?)\s+([a-z0-9_]+)", low)
            tid = m_al.group(1) if m_al and m_al.group(1) not in ("target", "railgun", "guns", "nose") else None
            actions.append({"kind": "assist", "params": {"mode": "ALIGN_TARGET", "target_id": tid}, "required_seat": "helm", "summary": f"RCS align nose{' ' + tid if tid else ''}"})
            matched = True
        elif any(k in low for k in ("fire railgun", "fire gun", "fire guns", "fire forward", "shoot")) or low == "fire":
            actions.append({"kind": "fire", "params": {}, "required_seat": "helm", "summary": "Fire fixed forward railgun"})
            matched = True
        elif any(k in low for k in ("refuel ship", "refuel")) or "service refuel" in low:
            actions.append({"kind": "service", "params": {"action": "refuel", "params": {}}, "required_seat": None, "summary": "Dock service -> refuel"})
            matched = True
        elif any(k in low for k in ("repair ship", "repair systems")) or "service repair" in low:
            actions.append({"kind": "service", "params": {"action": "repair", "params": {}}, "required_seat": None, "summary": "Dock service -> repair"})
            matched = True
        elif "rearm" in low:
            actions.append({"kind": "service", "params": {"action": "rearm", "params": {}}, "required_seat": None, "summary": "Dock service -> rearm"})
            matched = True
        elif (m_ldt := re.search(r"(?:install|equip|fit|loadout)\s+(standard|aux_fuel_tank|cargo_pod|jammer_pod|heavy_rail|torp_salvo_rack|rocket_pod|guided_missile_rack|smart_torp_bay|gimbal_rail)", low)):
            lid = m_ldt.group(1)
            actions.append({"kind": "loadout", "params": {"loadout_id": lid}, "required_seat": None, "summary": f"Drydock loadout -> {lid}"})
            matched = True
        elif (m_jmp := re.search(r"(?:jump|transit)\s+(?:to\s+)?(tycho_yards|ceres_ring|pallas_smelters|vesta_shadows|ganymede_patrol)", low)):
            sid = m_jmp.group(1)
            actions.append({"kind": "theater_jump", "params": {"sector_id": sid}, "required_seat": "helm", "summary": f"Gate jump -> {sid}"})
            matched = True
        elif any(k in low for k in ("drop cruise", "cruise 1")) or low in ("cruise 1x", "1x"):
            actions.append({"kind": "cruise_skip", "params": {"rate": 1}, "required_seat": "helm", "summary": "Cruise -> 1x"})
            matched = True
        elif re.search(r"cruise\s*(?:at|rate)?\s*(4|8)x?", low):
            rt = int(re.search(r"cruise\s*(?:at|rate)?\s*(4|8)x?", low).group(1))
            actions.append({"kind": "cruise_skip", "params": {"rate": rt}, "required_seat": "helm", "summary": f"Safe cruise -> {rt}x"})
            matched = True
        elif any(k in low for k in ("hold orbit", "enter orbit", "orbit hold", "circularize")):
            m_orb = re.search(r"(?:orbit|around)\s+([a-z0-9_]+)", low)
            bid = m_orb.group(1) if m_orb and m_orb.group(1) not in ("hold", "orbit", "now") else None
            actions.append({"kind": "assist", "params": {"mode": "ORBIT_HOLD", "target_id": bid}, "required_seat": "helm", "summary": f"Assist ORBIT_HOLD{' ' + bid if bid else ''}"})
            matched = True
        elif any(k in low for k in ("kill vel", "kill velocity", "match speed", "brake")):
            actions.append({"kind": "assist", "params": {"mode": "KILL_VELOCITY", "target_id": None}, "required_seat": "helm", "summary": "Assist KILL_VELOCITY"})
            matched = True
        elif any(k in low for k in ("hold attitude", "hold steady", "hold here")):
            actions.append({"kind": "assist", "params": {"mode": "HOLD_ATTITUDE", "target_id": None}, "required_seat": "helm", "summary": "Assist HOLD_ATTITUDE"})
            matched = True
        elif "undock" in low:
            actions.append({"kind": "undock", "params": {}, "required_seat": "helm", "summary": "Undock"})
            matched = True
        elif "dock" in low or "latch" in low:
            actions.append({"kind": "dock_latch", "params": {}, "required_seat": "helm", "summary": "Latch docking collar"})
            matched = True
        elif "sas off" in low:
            actions.append({"kind": "sas", "params": {"enabled": False}, "required_seat": "helm", "summary": "SAS -> OFF"})
            matched = True
        elif "sas on" in low:
            actions.append({"kind": "sas", "params": {"enabled": True}, "required_seat": "helm", "summary": "SAS -> ON"})
            matched = True

        if not matched:
            raise ValueError(f"unrecognized_phrase:{clause}")

    if not actions:
        raise ValueError("unrecognized_phrase")
    return actions


def build_plan_from_actions(draft_id, source_line, actions, held_seats, systems, *, advisor="deterministic"):
    """Build an immutable preview draft plan from validated structured actions."""
    req_seats = sorted({a["required_seat"] for a in actions if a.get("required_seat")})
    blocked = [s for s in req_seats if s not in held_seats]
    return {
        "draft_id": int(draft_id),
        "source_line": source_line.strip(),
        "actions": actions,
        "required_seats": req_seats,
        "blocked_seats": blocked,
        "impact": f"Fuel {systems.main_fuel_kg:.1f}kg (dV {systems.remaining_dv_mps:.0f}m/s), Temp {systems.drive_temp_k:.0f}K",
        "summary": " -> ".join(a["summary"] for a in actions),
        "advisor": advisor,
    }


def build_draft_plan(draft_id, line, held_seats, systems):
    actions = parse_phrase(line)
    return build_plan_from_actions(draft_id, line, actions, held_seats, systems)


def format_status(snapshot):
    """Format an authoritative v2 snapshot into a concise ShipOS terminal report."""
    reasons = ", ".join(snapshot["reasons"]) if snapshot["reasons"] else "nominal"
    seats = ", ".join(f"{k}:{'CLAIMED' if v else 'OPEN'}" for k, v in snapshot["seat_owners"].items())
    rad = "DEPLOYED" if snapshot.get("radiator_deployed", True) else f"RETRACTED (SINK {snapshot.get('heatsink_temp_k', 295.0):.0f}K)"
    comp = snapshot.get("compartments", {})
    atmo_str = (
        f"{comp.get('atmo_status', 'PRESSURIZED')} "
        f"({comp.get('mean_pressure_kpa', 101.3):.0f}kPa, VAC {comp.get('vacuum_count', 0)}, "
        f"FIRE {comp.get('fire_count', 0)}, DC {comp.get('dc_deck') or 'NONE'})"
    )
    juice_str = (
        f"JUICE {snapshot.get('juice_doses', 0)}/{snapshot.get('juice_doses_cap', 3)}"
        f"{'*' if snapshot.get('juice_active') else ''} (STIM {snapshot.get('stim_load', 0.0)*100:.0f}%)"
    )
    sec_str = f" | SECTOR {snapshot.get('sector_id')}" if snapshot.get("theater_enabled") else ""
    rcs_str = "UNLIM" if snapshot.get("unlimited_rcs") else f"{snapshot['rcs_fuel_kg']:.1f}kg"
    lines = [
        f"SHIP {snapshot['ship_id']} ({snapshot.get('hull_id', 'lab_ship')}/{snapshot.get('loadout_id', 'standard')}) | SCENARIO {snapshot['fixture']}{sec_str} T{snapshot['tick']} ({snapshot['sim_time_s']:.1f}s) | CR {snapshot.get('credits', 0)}",
        f"SEATS {seats} | ALERT {snapshot.get('alert_condition', 'GREEN')} | ARMED {snapshot['armed']} | SAS {snapshot.get('sas_enabled', True)} | DOCK {snapshot['dock_state']} | HUD {snapshot['hud_bus_online']}",
        f"RANGE {snapshot['range_m']:.1f}m | SPD {snapshot['speed_mps']:.2f}m/s | G {snapshot.get('accel_g', 0.0):.2f} | MASS {snapshot['mass_kg']:.1f}kg | dV {snapshot['remaining_dv_mps']:.1f}m/s",
        f"FUEL {snapshot['main_fuel_kg']:.1f}/{rcs_str} | TEMP {snapshot['drive_temp_k']:.0f}K | RAD {rad} | BUS {snapshot['reactor_cap']*100:.0f}% | STANDBY {snapshot.get('eng_policy', 'MANUAL')}",
        f"ATMO {atmo_str} | {juice_str}",
        f"PDC {snapshot.get('pdc_mode', 'INTERCEPT')} ({snapshot.get('pdc_status', 'nominal')}) | JAM {'ON' if snapshot.get('jammer_active') else 'OFF'} | IFF {snapshot.get('iff_mode', 'COALITION')} ({snapshot.get('iff_code', '')}) | TX Q:{len(snapshot.get('pending_comms', ()))}",
        f"ASSIST {snapshot['assist_mode']} ({snapshot['assist_phase']}) | TARGET {snapshot['target_id']} | POLICY {snapshot['policy']} | TETHER {snapshot.get('tether_state', 'FREE')} | STATUS {reasons}",
    ]
    return "\n".join(lines)
