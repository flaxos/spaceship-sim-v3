"""Story, Radio Hail & Branching Campaign DAG Linter + Dialogue Walkthrough Simulator (CS-03 · ADR-098).

Validates declarative `NarrativeDirector` hail graphs (`manifest["narrative"]`) and multi-mission
branching campaign arcs (`content/campaigns/<campaign_id>.json`):
- Cross-checks all 11 telemetry/state hail triggers against scenario contacts, berths, subsystems,
  IFF modes, black boxes, flags, and upstream hail/choice IDs.
- Detects `after_hail` cycles, unreachable flag-gated hails, invalid/missing `timeout_choice`
  fallbacks, `< 1800`-tick (`30 s`) rushed interactive timers, and unsatisfiable objective flags/boxes.
- Provides a pure-Python interactive Dialogue Walkthrough Simulator (`simulate_narrative_walkthrough`)
  evaluating `require_iff` bluff checks, faction reputation deltas, flag mutations, and blocked triggers.
- Validates multi-mission campaign DAGs for acyclicity, entry-to-finale reachability, orphan mission
  nodes, and cross-mission flag / black-box dead-ends across Acts.
"""
from __future__ import annotations

import copy
from typing import Any

from ..narrative import FACTIONS
from ..sensors import VALID_IFF_MODES
from ..subsystems import SUBSYSTEM_KEYS
from .mission_editor import MIN_INTERACTIVE_HAIL_TICKS, VALID_AI_PROFILES
from .weapons_schema import validate_identifier
import re

_STORY_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _validate_story_id(raw: Any, field_name: str = "id") -> str:
    val = str(raw or "").strip().lower()
    if not _STORY_ID_RE.match(val):
        raise ValueError(f"invalid_{field_name}:{val!r}_must_match_[a-z][a-z0-9_]{{0,63}}")
    return val

STOCK_CAMPAIGN_IDS = frozenset({"iron_in_the_dust"})
VALID_ALERT_SEVERITIES = frozenset({"INFO", "WARNING", "CRITICAL"})
VALID_CAMPAIGN_OUTCOMES = frozenset({"SUCCESS", "PARTIAL", "WITHDRAWN", "FAILED", "ABORTED", "SURVIVED"})


def _clean_flag_value(val: Any) -> bool | int | float | str:
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return round(val, 4)
    return str(val)


def _extract_scenario_entities(scenario_context: dict[str, Any] | None) -> tuple[set[str], set[str], set[str]]:
    """Return `(contact_ids, berth_ids, contacts_with_subsystems)` from an optional scenario manifest."""
    if not isinstance(scenario_context, dict):
        return set(), set(), set()
    contact_ids: set[str] = set()
    berth_ids: set[str] = set()
    sub_contacts: set[str] = set()
    berth = scenario_context.get("berth")
    if isinstance(berth, dict) and berth.get("id"):
        berth_ids.add(str(berth["id"]))
    for c in scenario_context.get("contacts") or ():
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = str(c["id"])
        contact_ids.add(cid)
        if c.get("kind") == "berth":
            berth_ids.add(cid)
        if c.get("subsystems") or c.get("kind") in ("hostile", "ship"):
            sub_contacts.add(cid)
    return contact_ids, berth_ids, sub_contacts


def _validate_effects_block(
    raw_effects: Any,
    *,
    hail_id: str,
    choice_id: str,
    black_box_ids: set[str],
    contact_ids: set[str],
    has_scenario_ctx: bool,
    producible_flags: dict[str, set[Any]],
    producible_boxes: set[str],
    factions_touched: set[str],
    depth: int = 0,
) -> tuple[dict[str, Any], int]:
    """Validate and normalize a choice `effects` (or nested `fail_effects`) dictionary.

    Returns `(normalized_effects, iff_bluff_count)`.
    """
    if raw_effects is None:
        return {}, 0
    if not isinstance(raw_effects, dict):
        raise ValueError(f"hail_choice_effects_must_be_object:{hail_id}.{choice_id}")
    if depth > 2:
        raise ValueError(f"hail_choice_effects_nesting_too_deep:{hail_id}.{choice_id}")

    out: dict[str, Any] = {}
    bluff_count = 0

    if "require_iff" in raw_effects and raw_effects["require_iff"] is not None and str(raw_effects["require_iff"]).strip():
        req_iff = str(raw_effects["require_iff"]).strip().upper()
        if req_iff not in VALID_IFF_MODES:
            raise ValueError(f"invalid_require_iff:{hail_id}.{choice_id}:{req_iff}")
        out["require_iff"] = req_iff
        bluff_count += 1

    if "set_contact_hostile" in raw_effects and raw_effects["set_contact_hostile"] is not None:
        sch = raw_effects["set_contact_hostile"]
        if not isinstance(sch, dict):
            raise ValueError(f"set_contact_hostile_must_be_object:{hail_id}.{choice_id}")
        norm_sch: dict[str, bool] = {}
        for cid_raw, h_val in sch.items():
            cid = validate_identifier(cid_raw, "contact_id")
            if has_scenario_ctx and cid not in contact_ids:
                raise ValueError(f"unknown_contact_in_effects:{hail_id}.{choice_id}:{cid}")
            norm_sch[cid] = bool(h_val)
        if norm_sch:
            out["set_contact_hostile"] = norm_sch

    if "set_contact_ai" in raw_effects and raw_effects["set_contact_ai"] is not None:
        sca = raw_effects["set_contact_ai"]
        if not isinstance(sca, dict):
            raise ValueError(f"set_contact_ai_must_be_object:{hail_id}.{choice_id}")
        norm_sca: dict[str, str] = {}
        for cid_raw, prof_raw in sca.items():
            cid = validate_identifier(cid_raw, "contact_id")
            if has_scenario_ctx and cid not in contact_ids:
                raise ValueError(f"unknown_contact_in_effects:{hail_id}.{choice_id}:{cid}")
            prof = str(prof_raw or "").strip()
            if prof not in VALID_AI_PROFILES:
                raise ValueError(f"invalid_ai_profile_in_effects:{hail_id}.{choice_id}:{prof}")
            norm_sca[cid] = prof
        if norm_sca:
            out["set_contact_ai"] = norm_sca

    if "reputation" in raw_effects and raw_effects["reputation"] is not None:
        rep = raw_effects["reputation"]
        if not isinstance(rep, dict):
            raise ValueError(f"reputation_effects_must_be_object:{hail_id}.{choice_id}")
        norm_rep: dict[str, int] = {}
        for fac_raw, delta_raw in rep.items():
            fac = str(fac_raw or "").strip().lower()
            if fac not in FACTIONS:
                raise ValueError(f"unknown_faction_in_effects:{hail_id}.{choice_id}:{fac}")
            delta = int(delta_raw)
            if delta < -100 or delta > 100:
                raise ValueError(f"reputation_delta_out_of_bounds:{hail_id}.{choice_id}:{fac}={delta}")
            if delta != 0:
                norm_rep[fac] = delta
                factions_touched.add(fac)
        if norm_rep:
            out["reputation"] = norm_rep

    if "set_flag" in raw_effects and raw_effects["set_flag"] is not None:
        sf = raw_effects["set_flag"]
        if not isinstance(sf, dict):
            raise ValueError(f"set_flag_must_be_object:{hail_id}.{choice_id}")
        norm_sf: dict[str, Any] = {}
        for fk_raw, fv_raw in sf.items():
            fk = _validate_story_id(fk_raw, "flag_id")
            fv = _clean_flag_value(fv_raw)
            norm_sf[fk] = fv
            producible_flags.setdefault(fk, set()).add(fv)
        if norm_sf:
            out["set_flag"] = norm_sf

    if "grant_credits" in raw_effects and raw_effects["grant_credits"] not in (None, 0, ""):
        cred = int(raw_effects["grant_credits"])
        if cred < -50000 or cred > 50000:
            raise ValueError(f"grant_credits_out_of_bounds:{hail_id}.{choice_id}:{cred}")
        if cred != 0:
            out["grant_credits"] = cred

    if "unlock_black_box" in raw_effects and raw_effects["unlock_black_box"] is not None:
        ubb = raw_effects["unlock_black_box"]
        if isinstance(ubb, str):
            ubb = [ubb] if ubb.strip() else []
        if not isinstance(ubb, (list, tuple)):
            raise ValueError(f"unlock_black_box_must_be_list:{hail_id}.{choice_id}")
        norm_ubb: list[str] = []
        for bid_raw in ubb:
            bid = _validate_story_id(bid_raw, "black_box_id")
            if bid not in black_box_ids:
                raise ValueError(f"unknown_black_box_in_effects:{hail_id}.{choice_id}:{bid}")
            if bid not in norm_ubb:
                norm_ubb.append(bid)
                producible_boxes.add(bid)
        if norm_ubb:
            out["unlock_black_box"] = norm_ubb

    if "alert" in raw_effects and raw_effects["alert"] is not None:
        al = raw_effects["alert"]
        if not isinstance(al, dict):
            raise ValueError(f"alert_effect_must_be_object:{hail_id}.{choice_id}")
        sev = str(al.get("severity") or "INFO").strip().upper()
        if sev not in VALID_ALERT_SEVERITIES:
            raise ValueError(f"invalid_alert_severity:{hail_id}.{choice_id}:{sev}")
        txt = str(al.get("text") or "").strip()
        if txt:
            out["alert"] = {"severity": sev, "text": txt[:240]}

    if "end_outcome" in raw_effects and raw_effects["end_outcome"] not in (None, ""):
        eo = str(raw_effects["end_outcome"]).strip().upper()
        if not eo or len(eo) > 64:
            raise ValueError(f"invalid_end_outcome:{hail_id}.{choice_id}")
        out["end_outcome"] = eo

    if "fail_effects" in raw_effects and raw_effects["fail_effects"] is not None:
        fe, sub_bluff = _validate_effects_block(
            raw_effects["fail_effects"],
            hail_id=hail_id,
            choice_id=f"{choice_id}.fail_effects",
            black_box_ids=black_box_ids,
            contact_ids=contact_ids,
            has_scenario_ctx=has_scenario_ctx,
            producible_flags=producible_flags,
            producible_boxes=producible_boxes,
            factions_touched=factions_touched,
            depth=depth + 1,
        )
        bluff_count += sub_bluff
        if fe:
            out["fail_effects"] = fe

    return out, bluff_count


def evaluate_narrative_design(
    narrative_input: dict[str, Any],
    *,
    scenario_context: dict[str, Any] | None = None,
    incoming_flags: dict[str, Any] | None = None,
    registry: Any = None,
) -> dict[str, Any]:
    """Validate a `NarrativeDirector` configuration and lint its radio-hail & flag DAG."""
    if not isinstance(narrative_input, dict):
        raise ValueError("narrative_must_be_object")

    has_scenario_ctx = isinstance(scenario_context, dict)
    contact_ids, berth_ids, sub_contacts = _extract_scenario_entities(scenario_context)
    warnings: list[str] = []

    raw_mid = str(
        narrative_input.get("mission_id")
        or (scenario_context.get("scenario_id") if isinstance(scenario_context, dict) else "")
        or "custom_story_01"
    ).strip().lower()
    mission_id = validate_identifier(raw_mid, "mission_id")

    briefing = str(
        narrative_input.get("briefing")
        or (scenario_context.get("briefing") if isinstance(scenario_context, dict) else "")
        or (scenario_context.get("title") if isinstance(scenario_context, dict) else "")
        or mission_id
    ).strip()
    if len(briefing) > 600:
        raise ValueError("narrative_briefing_too_long")

    # 1. Initial reputation & initial flags
    init_rep_raw = narrative_input.get("initial_reputation") or {}
    if not isinstance(init_rep_raw, dict):
        raise ValueError("initial_reputation_must_be_object")
    norm_init_rep: dict[str, int] = {}
    factions_touched: set[str] = set()
    for fk, fv in init_rep_raw.items():
        f_clean = str(fk or "").strip().lower()
        if f_clean not in FACTIONS:
            raise ValueError(f"unknown_faction_in_initial_reputation:{f_clean}")
        iv = max(-100, min(100, int(fv)))
        norm_init_rep[f_clean] = iv
        if iv != 0:
            factions_touched.add(f_clean)

    init_flags_raw = narrative_input.get("initial_flags") or {}
    if not isinstance(init_flags_raw, dict):
        raise ValueError("initial_flags_must_be_object")
    norm_init_flags: dict[str, Any] = {}
    producible_flags: dict[str, set[Any]] = {}
    for fk, fv in init_flags_raw.items():
        f_id = _validate_story_id(fk, "flag_id")
        c_val = _clean_flag_value(fv)
        norm_init_flags[f_id] = c_val
        producible_flags.setdefault(f_id, set()).add(c_val)

    if isinstance(incoming_flags, dict):
        for fk, fv in incoming_flags.items():
            if isinstance(fv, (set, list, tuple)):
                for item in fv:
                    producible_flags.setdefault(str(fk), set()).add(_clean_flag_value(item))
            else:
                producible_flags.setdefault(str(fk), set()).add(_clean_flag_value(fv))

    # 2. Black boxes
    raw_boxes = narrative_input.get("black_boxes") or ()
    if not isinstance(raw_boxes, (list, tuple)):
        raise ValueError("black_boxes_must_be_list")
    norm_boxes: list[dict[str, Any]] = []
    black_box_ids: set[str] = set()
    producible_boxes: set[str] = set()
    for idx_b, b_raw in enumerate(raw_boxes):
        if not isinstance(b_raw, dict):
            raise ValueError(f"black_box_must_be_object:{idx_b}")
        bid = _validate_story_id(b_raw.get("id"), "black_box_id")
        if bid in black_box_ids:
            raise ValueError(f"duplicate_black_box_id:{bid}")
        black_box_ids.add(bid)
        title = str(b_raw.get("title") or bid).strip()
        summary = str(b_raw.get("summary") or "").strip()
        if not title or len(title) > 120:
            raise ValueError(f"invalid_black_box_title:{bid}")
        b_entry: dict[str, Any] = {
            "id": bid,
            "title": title,
            "summary": summary[:480],
        }
        src_id = str(b_raw.get("source_id") or "").strip()
        berth_id = str(b_raw.get("berth_id") or "").strip()
        if src_id:
            src_clean = validate_identifier(src_id, "source_id")
            if has_scenario_ctx and src_clean not in contact_ids and src_clean not in berth_ids:
                raise ValueError(f"black_box_unknown_source_contact:{bid}:{src_clean}")
            b_entry["source_id"] = src_clean
            producible_boxes.add(bid)
        if berth_id:
            berth_clean = validate_identifier(berth_id, "berth_id")
            if has_scenario_ctx and berth_clean not in berth_ids and berth_clean not in contact_ids:
                raise ValueError(f"black_box_unknown_berth:{bid}:{berth_clean}")
            b_entry["berth_id"] = berth_clean
            producible_boxes.add(bid)
        if "proximity_m" in b_raw and b_raw["proximity_m"] is not None:
            prox = float(b_raw["proximity_m"])
            if prox < 10.0 or prox > 5000.0:
                raise ValueError(f"black_box_proximity_out_of_bounds:{bid}:{prox}")
            b_entry["proximity_m"] = round(prox, 1)
        norm_boxes.append(b_entry)

    # 3. First pass over hails: IDs, choices, timeouts, effects, and producible flags/boxes
    raw_hails = narrative_input.get("hails") or ()
    if not isinstance(raw_hails, (list, tuple)):
        raise ValueError("hails_must_be_list")
    norm_hails: list[dict[str, Any]] = []
    hail_choices_map: dict[str, set[str]] = {}
    hail_flag_producers: dict[str, set[tuple[str, Any]]] = {}
    total_choices = 0
    total_bluffs = 0

    for idx_h, h_raw in enumerate(raw_hails):
        if not isinstance(h_raw, dict):
            raise ValueError(f"hail_must_be_object:{idx_h}")
        hid = _validate_story_id(h_raw.get("id"), "hail_id")
        if hid in hail_choices_map:
            raise ValueError(f"duplicate_hail_id:{hid}")
        sender = str(h_raw.get("sender") or h_raw.get("speaker") or "").strip()
        if not sender or len(sender) > 96:
            raise ValueError(f"invalid_hail_sender:{hid}")
        fac = str(h_raw.get("faction") or "").strip().lower()
        if fac and fac not in FACTIONS:
            raise ValueError(f"unknown_hail_faction:{hid}:{fac}")
        if fac:
            factions_touched.add(fac)
        text = str(h_raw.get("text") or "").strip()
        if not text or len(text) > 640:
            raise ValueError(f"invalid_hail_text:{hid}")

        raw_choices = h_raw.get("choices") or ()
        if not isinstance(raw_choices, (list, tuple)):
            raise ValueError(f"hail_choices_must_be_list:{hid}")
        norm_choices: list[dict[str, Any]] = []
        cids: set[str] = set()
        produced_here: set[tuple[str, Any]] = set()

        for idx_c, ch_raw in enumerate(raw_choices):
            if not isinstance(ch_raw, dict):
                raise ValueError(f"hail_choice_must_be_object:{hid}.{idx_c}")
            cid = _validate_story_id(ch_raw.get("id"), "choice_id")
            if cid in cids:
                raise ValueError(f"duplicate_choice_id:{hid}.{cid}")
            cids.add(cid)
            lbl = str(ch_raw.get("label") or "").strip()
            if not lbl or len(lbl) > 220:
                raise ValueError(f"invalid_choice_label:{hid}.{cid}")

            before_flags = {k: set(v) for k, v in producible_flags.items()}
            eff, bluffs = _validate_effects_block(
                ch_raw.get("effects"),
                hail_id=hid,
                choice_id=cid,
                black_box_ids=black_box_ids,
                contact_ids=contact_ids,
                has_scenario_ctx=has_scenario_ctx,
                producible_flags=producible_flags,
                producible_boxes=producible_boxes,
                factions_touched=factions_touched,
            )
            for fk, vals in producible_flags.items():
                old_vals = before_flags.get(fk, set())
                for nv in vals - old_vals:
                    produced_here.add((fk, nv))
            total_bluffs += bluffs
            total_choices += 1
            ch_entry: dict[str, Any] = {"id": cid, "label": lbl}
            if eff:
                ch_entry["effects"] = eff
            norm_choices.append(ch_entry)

        hail_choices_map[hid] = cids
        hail_flag_producers[hid] = produced_here

        h_entry: dict[str, Any] = {
            "id": hid,
            "sender": sender,
            "text": text,
            "trigger": {},
            "choices": norm_choices,
        }
        if fac:
            h_entry["faction"] = fac

        t_ticks = h_raw.get("timeout_ticks")
        if t_ticks is not None and t_ticks != "":
            t_int = int(t_ticks)
            if len(norm_choices) >= 1 and t_int < MIN_INTERACTIVE_HAIL_TICKS:
                raise ValueError(
                    f"audit_violation:hail_timeout_too_short:{hid}={t_int}t<{MIN_INTERACTIVE_HAIL_TICKS}t"
                )
            if t_int <= 0 or t_int > 216000:
                raise ValueError(f"hail_timeout_out_of_bounds:{hid}:{t_int}")
            h_entry["timeout_ticks"] = t_int

        t_choice = h_raw.get("timeout_choice")
        if t_choice is not None and str(t_choice).strip():
            tc_str = str(t_choice).strip()
            if tc_str not in cids:
                raise ValueError(f"invalid_timeout_choice:{hid}:{tc_str}")
            h_entry["timeout_choice"] = tc_str
        elif "timeout_ticks" in h_entry and len(norm_choices) > 1:
            warnings.append(
                f"Hail '{hid}' has timeout_ticks={h_entry['timeout_ticks']} without explicit timeout_choice (defaults to '{norm_choices[0]['id']}')."
            )

        norm_hails.append(h_entry)

    # Check if any black box has neither physical source/berth nor comms unlock
    for b_entry in norm_boxes:
        bid = b_entry["id"]
        if bid not in producible_boxes:
            warnings.append(
                f"Black box '{bid}' has no source_id, berth_id, or choice unlock_black_box effect."
            )

    # 4. Second pass: validate triggers & construct hail dependency DAG
    allowed_trig_keys = {
        "tick_gte",
        "sensor_ping",
        "breach_detected",
        "range_lte",
        "target_subsystem_disabled",
        "hard_latched",
        "iff_mode",
        "tether_attached",
        "black_box_recovered",
        "flag_set",
        "after_hail",
    }
    dag_edges: list[dict[str, str]] = []
    prereq_graph: dict[str, set[str]] = {h["id"]: set() for h in norm_hails}

    for idx_h, h_raw in enumerate(raw_hails):
        h_entry = norm_hails[idx_h]
        hid = h_entry["id"]
        trig_raw = h_raw.get("trigger") or {}
        if not isinstance(trig_raw, dict):
            raise ValueError(f"hail_trigger_must_be_object:{hid}")
        if trig_raw.get("type") == "tick_gte" and "tick" in trig_raw:
            trig_raw = {k: v for k, v in trig_raw.items() if k not in ("type", "tick")}
            trig_raw["tick_gte"] = trig_raw.get("tick_gte", h_raw["trigger"]["tick"])
        unknown_t = set(trig_raw.keys()) - allowed_trig_keys
        if unknown_t:
            raise ValueError(f"unknown_hail_trigger_keys:{hid}:{sorted(unknown_t)}")

        norm_trig: dict[str, Any] = {}
        if "tick_gte" in trig_raw and trig_raw["tick_gte"] is not None:
            tg = int(trig_raw["tick_gte"])
            if tg < 0:
                raise ValueError(f"negative_tick_gte:{hid}:{tg}")
            norm_trig["tick_gte"] = tg

        if trig_raw.get("sensor_ping"):
            norm_trig["sensor_ping"] = True

        if trig_raw.get("breach_detected"):
            norm_trig["breach_detected"] = True

        if "range_lte" in trig_raw and trig_raw["range_lte"] is not None:
            rcfg = trig_raw["range_lte"]
            if not isinstance(rcfg, dict):
                raise ValueError(f"range_lte_must_be_object:{hid}")
            tid = validate_identifier(rcfg.get("target_id"), "target_id")
            if has_scenario_ctx and tid not in contact_ids and tid not in berth_ids:
                raise ValueError(f"unknown_contact_in_range_lte:{hid}:{tid}")
            max_m = float(rcfg.get("m", 0.0))
            if max_m <= 0.0 or max_m > 5_000_000.0:
                raise ValueError(f"invalid_range_lte_m:{hid}:{max_m}")
            norm_trig["range_lte"] = {"target_id": tid, "m": round(max_m, 1)}

        if "target_subsystem_disabled" in trig_raw and trig_raw["target_subsystem_disabled"] is not None:
            tcfg = trig_raw["target_subsystem_disabled"]
            if isinstance(tcfg, str):
                tid = validate_identifier(tcfg, "target_id")
                sub_name = ""
            elif isinstance(tcfg, dict):
                tid = validate_identifier(tcfg.get("target_id"), "target_id")
                sub_name = str(tcfg.get("subsystem") or "").strip().lower()
            else:
                raise ValueError(f"invalid_target_subsystem_disabled:{hid}")
            if has_scenario_ctx and tid not in contact_ids:
                raise ValueError(f"unknown_contact_in_subsystem_trigger:{hid}:{tid}")
            if has_scenario_ctx and sub_contacts and tid not in sub_contacts:
                warnings.append(f"Hail '{hid}' checks subsystems on '{tid}', which has no subsystems configured.")
            if sub_name and sub_name not in SUBSYSTEM_KEYS:
                raise ValueError(f"unknown_subsystem_in_trigger:{hid}:{sub_name}")
            norm_trig["target_subsystem_disabled"] = (
                {"target_id": tid, "subsystem": sub_name} if sub_name else {"target_id": tid}
            )

        if "hard_latched" in trig_raw and trig_raw["hard_latched"] not in (None, False, ""):
            hl = trig_raw["hard_latched"]
            if isinstance(hl, bool):
                norm_trig["hard_latched"] = True
            else:
                bid = validate_identifier(hl, "berth_id")
                if has_scenario_ctx and berth_ids and bid not in berth_ids:
                    raise ValueError(f"unknown_berth_in_hard_latched:{hid}:{bid}")
                norm_trig["hard_latched"] = bid

        if "iff_mode" in trig_raw and trig_raw["iff_mode"] not in (None, ""):
            im = str(trig_raw["iff_mode"]).strip().upper()
            if im not in VALID_IFF_MODES:
                raise ValueError(f"invalid_trigger_iff_mode:{hid}:{im}")
            norm_trig["iff_mode"] = im

        if "tether_attached" in trig_raw and trig_raw["tether_attached"] not in (None, ""):
            tid = validate_identifier(trig_raw["tether_attached"], "target_id")
            if has_scenario_ctx and tid not in contact_ids:
                raise ValueError(f"unknown_contact_in_tether_trigger:{hid}:{tid}")
            norm_trig["tether_attached"] = tid

        if "black_box_recovered" in trig_raw and trig_raw["black_box_recovered"] not in (None, ""):
            bb_id = validate_identifier(trig_raw["black_box_recovered"], "black_box_id")
            if bb_id not in black_box_ids:
                raise ValueError(f"unknown_black_box_in_trigger:{hid}:{bb_id}")
            if bb_id not in producible_boxes:
                raise ValueError(f"unreachable_hail_black_box:{hid}:{bb_id}")
            norm_trig["black_box_recovered"] = bb_id

        if "flag_set" in trig_raw and trig_raw["flag_set"] not in (None, "", {}):
            fcfg = trig_raw["flag_set"]
            if isinstance(fcfg, str):
                fk = validate_identifier(fcfg, "flag_id")
                req_pairs = [(fk, True)]
                norm_trig["flag_set"] = fk
            elif isinstance(fcfg, dict):
                norm_fdict: dict[str, Any] = {}
                req_pairs = []
                for fk_raw, fv_raw in fcfg.items():
                    fk = validate_identifier(fk_raw, "flag_id")
                    fv = _clean_flag_value(fv_raw)
                    norm_fdict[fk] = fv
                    req_pairs.append((fk, fv))
                norm_trig["flag_set"] = norm_fdict
            else:
                raise ValueError(f"invalid_flag_set_trigger:{hid}")

            for fk, fv in req_pairs:
                known_vals = producible_flags.get(fk, set())
                if isinstance(fcfg, str):
                    # Truthy check in NarrativeDirector: any truthy producible value satisfies `flag_set: "name"`
                    satisfiable = any(bool(v) for v in known_vals)
                else:
                    satisfiable = fv in known_vals
                if not satisfiable:
                    raise ValueError(f"unreachable_hail_flag:{hid}:{fk}={fv}")
                # Record flag dependency edges if flag is NOT pre-satisfied in initial_flags/incoming_flags
                pre_sat = (
                    bool(norm_init_flags.get(fk))
                    if isinstance(fcfg, str)
                    else (fk in norm_init_flags and norm_init_flags[fk] == fv)
                )
                if not pre_sat and isinstance(incoming_flags, dict) and fk in incoming_flags:
                    pre_sat = True
                if not pre_sat:
                    producers = [
                        other_hid
                        for other_hid, pairs in hail_flag_producers.items()
                        if other_hid != hid and any(pk == fk and (bool(pv) if isinstance(fcfg, str) else pv == fv) for pk, pv in pairs)
                    ]
                    if not producers:
                        raise ValueError(f"unreachable_hail_flag_self_only:{hid}:{fk}={fv}")
                    for ph in producers:
                        dag_edges.append({"from": ph, "to": hid, "kind": "flag_set", "label": f"{fk}={fv}"})
                    if len(producers) == 1:
                        prereq_graph[hid].add(producers[0])

        if "after_hail" in trig_raw and trig_raw["after_hail"] not in (None, "", {}):
            ah = trig_raw["after_hail"]
            if isinstance(ah, str):
                ref_hid = _validate_story_id(ah, "hail_id")
                ref_cid = ""
            elif isinstance(ah, dict):
                ref_hid = _validate_story_id(ah.get("hail_id"), "hail_id")
                ref_cid = str(ah.get("choice_id") or "").strip()
            else:
                raise ValueError(f"invalid_after_hail_trigger:{hid}")
            if ref_hid == hid:
                raise ValueError(f"narrative_hail_cycle_detected:{hid}->{hid}")
            if ref_hid not in hail_choices_map:
                raise ValueError(f"dangling_after_hail_ref:{hid}:{ref_hid}")
            if ref_cid:
                if ref_cid not in hail_choices_map[ref_hid]:
                    raise ValueError(f"dangling_after_hail_choice_ref:{hid}:{ref_hid}.{ref_cid}")
                norm_trig["after_hail"] = {"hail_id": ref_hid, "choice_id": ref_cid}
                dag_edges.append({"from": ref_hid, "to": hid, "kind": "after_hail", "label": ref_cid})
            else:
                norm_trig["after_hail"] = ref_hid
                dag_edges.append({"from": ref_hid, "to": hid, "kind": "after_hail", "label": "*"})
            prereq_graph[hid].add(ref_hid)

        h_entry["trigger"] = norm_trig

    # 5. Cycle detection & max dependency chain depth on hail prerequisite graph
    visit_state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    depth_memo: dict[str, int] = {}

    def _dfs_hail(node_id: str) -> int:
        st = visit_state.get(node_id, 0)
        if st == 1:
            raise ValueError(f"narrative_hail_cycle_detected:{node_id}")
        if st == 2:
            return depth_memo[node_id]
        visit_state[node_id] = 1
        max_parent = 0
        for parent_id in prereq_graph.get(node_id, ()):
            max_parent = max(max_parent, 1 + _dfs_hail(parent_id))
        visit_state[node_id] = 2
        depth_memo[node_id] = max_parent
        return max_parent

    max_chain_depth = 0
    for h_entry in norm_hails:
        max_chain_depth = max(max_chain_depth, _dfs_hail(h_entry["id"]))

    # 6. Cross-check scenario campaign_mission victory_conditions requiring narrative flags / black boxes
    if has_scenario_ctx and isinstance(scenario_context, dict):
        obj = scenario_context.get("objective") or {}
        if isinstance(obj, dict) and obj.get("type") == "campaign_mission":
            for vc in obj.get("victory_conditions") or ():
                if not isinstance(vc, dict):
                    continue
                if vc.get("kind") == "recover_black_box":
                    want_bb = str(vc.get("black_box_id") or "").strip()
                    if want_bb and want_bb not in producible_boxes:
                        raise ValueError(f"unsatisfiable_objective_black_box:{want_bb}")
                elif vc.get("kind") == "flag_set":
                    want_flag = str(vc.get("flag") or "").strip()
                    want_val = vc.get("value", True)
                    known_vals = producible_flags.get(want_flag, set())
                    if want_flag and want_val not in known_vals:
                        raise ValueError(f"unsatisfiable_objective_flag:{want_flag}={want_val}")

    resolved: dict[str, Any] = {
        "mission_id": mission_id,
        "briefing": briefing,
        "hails": norm_hails,
        "black_boxes": norm_boxes,
    }
    if norm_init_rep:
        resolved["initial_reputation"] = norm_init_rep
    if norm_init_flags:
        resolved["initial_flags"] = norm_init_flags
    if isinstance(narrative_input.get("comms"), list):
        resolved["comms"] = copy.deepcopy(narrative_input["comms"])

    metrics = {
        "mission_id": mission_id,
        "hail_count": len(norm_hails),
        "choice_count": total_choices,
        "black_box_count": len(norm_boxes),
        "iff_bluff_count": total_bluffs,
        "max_chain_depth": max_chain_depth,
        "producible_flags": {k: sorted(str(x) for x in v) for k, v in sorted(producible_flags.items())},
        "producible_black_boxes": sorted(producible_boxes),
        "factions_touched": sorted(factions_touched),
        "dag_edges": dag_edges,
    }
    return {
        "valid": True,
        "resolved": resolved,
        "metrics": metrics,
        "warnings": warnings,
    }


def simulate_narrative_walkthrough(
    narrative_input: dict[str, Any],
    *,
    steps: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    initial_iff: str = "COALITION",
    iff_compromised: bool = False,
    scenario_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic pure-Python dry-runner for interactive story authoring & bluff testing."""
    ev = evaluate_narrative_design(narrative_input, scenario_context=scenario_context)
    cfg = ev["resolved"]

    cur_iff = str(initial_iff or "COALITION").strip().upper()
    if cur_iff not in VALID_IFF_MODES:
        cur_iff = "COALITION"
    cur_compromised = bool(iff_compromised)
    cur_tick = 0
    ping_seen = False
    breach_seen = False
    latched_berths: set[str] = set()
    any_latched = False
    tethered_targets: set[str] = set()
    range_map_m: dict[str, float] = {}
    disabled_subsystems: dict[str, set[str]] = {}

    reputation: dict[str, int] = {
        f: int((cfg.get("initial_reputation") or {}).get(f, 0)) for f in FACTIONS
    }
    flags: dict[str, Any] = copy.deepcopy(cfg.get("initial_flags") or {})
    recovered_boxes: dict[str, dict[str, Any]] = {}
    boxes_by_id = {b["id"]: b for b in cfg.get("black_boxes") or ()}
    hails_by_id = {h["id"]: h for h in cfg.get("hails") or ()}

    resolved_hails: dict[str, str] = {}
    credits_delta = 0
    contact_mutations: dict[str, dict[str, Any]] = {}
    pending_outcome: str | None = None
    transcript: list[dict[str, Any]] = []

    def _unmet_reasons(h: dict[str, Any]) -> list[str]:
        trig = h.get("trigger") or {}
        reasons: list[str] = []
        if "tick_gte" in trig and cur_tick < int(trig["tick_gte"]):
            reasons.append(f"tick >= {trig['tick_gte']} (now {cur_tick})")
        if trig.get("sensor_ping") and not ping_seen:
            reasons.append("active LIDAR sensor_ping")
        if trig.get("breach_detected") and not breach_seen:
            reasons.append("hull breach_detected")
        if "range_lte" in trig:
            tid = str(trig["range_lte"]["target_id"])
            max_m = float(trig["range_lte"]["m"])
            if range_map_m.get(tid, float("inf")) > max_m:
                reasons.append(f"range to {tid} <= {max_m:.0f} m")
        if "target_subsystem_disabled" in trig:
            tcfg = trig["target_subsystem_disabled"]
            tid = str(tcfg["target_id"])
            sub_n = str(tcfg.get("subsystem") or "")
            dis = disabled_subsystems.get(tid, set())
            if sub_n and sub_n not in dis:
                reasons.append(f"{tid}.{sub_n} disabled")
            elif not sub_n and not dis:
                reasons.append(f"{tid} any subsystem disabled")
        if "hard_latched" in trig:
            hl = trig["hard_latched"]
            if isinstance(hl, bool):
                if not any_latched:
                    reasons.append("hard_latched at any berth")
            elif str(hl) not in latched_berths:
                reasons.append(f"hard_latched at {hl}")
        if "iff_mode" in trig:
            want_iff = str(trig["iff_mode"]).upper()
            if cur_iff != want_iff:
                reasons.append(f"IFF == {want_iff} (now {cur_iff})")
        if "tether_attached" in trig:
            want_t = str(trig["tether_attached"])
            if want_t not in tethered_targets:
                reasons.append(f"tether_attached to {want_t}")
        if "black_box_recovered" in trig:
            want_b = str(trig["black_box_recovered"])
            if want_b not in recovered_boxes:
                reasons.append(f"black_box_recovered:{want_b}")
        if "flag_set" in trig:
            fcfg = trig["flag_set"]
            if isinstance(fcfg, dict):
                for fk, fv in fcfg.items():
                    if flags.get(fk) != fv:
                        reasons.append(f"flag {fk}=={fv}")
            elif not flags.get(str(fcfg)):
                reasons.append(f"flag {fcfg} truthy")
        if "after_hail" in trig:
            ah = trig["after_hail"]
            ref_h = str(ah["hail_id"]) if isinstance(ah, dict) else str(ah)
            ref_c = str(ah.get("choice_id") or "") if isinstance(ah, dict) else ""
            if ref_h not in resolved_hails:
                reasons.append(f"after_hail {ref_h}")
            elif ref_c and resolved_hails[ref_h] != ref_c:
                reasons.append(f"after_hail {ref_h} choice={ref_c} (chose {resolved_hails[ref_h]})")
        return reasons

    def _apply_sim_effects(eff: dict[str, Any], hail_id: str, choice_id: str) -> str:
        nonlocal credits_delta, pending_outcome
        if not eff:
            return "APPLIED"
        if "require_iff" in eff:
            req = str(eff["require_iff"]).upper()
            if cur_iff != req or cur_compromised:
                _apply_sim_effects(eff.get("fail_effects") or {}, hail_id, choice_id)
                return f"BLUFF_FAILED (required {req}, ship was {cur_iff}{' COMPROMISED' if cur_compromised else ''})"
        for cid, hval in (eff.get("set_contact_hostile") or {}).items():
            contact_mutations.setdefault(cid, {})["hostile"] = bool(hval)
        for cid, prof in (eff.get("set_contact_ai") or {}).items():
            contact_mutations.setdefault(cid, {})["ai_profile"] = str(prof)
        for fac, delta in (eff.get("reputation") or {}).items():
            reputation[fac] = int(reputation.get(fac, 0)) + int(delta)
        for fk, fv in (eff.get("set_flag") or {}).items():
            flags[fk] = fv
        if eff.get("grant_credits"):
            credits_delta += int(eff["grant_credits"])
        for bid in eff.get("unlock_black_box") or ():
            if bid in boxes_by_id and bid not in recovered_boxes:
                recovered_boxes[bid] = {**copy.deepcopy(boxes_by_id[bid]), "method": "comms", "tick": cur_tick}
        if eff.get("alert"):
            transcript.append({
                "kind": "alert",
                "tick": cur_tick,
                "severity": eff["alert"]["severity"],
                "text": eff["alert"]["text"],
            })
        if eff.get("end_outcome"):
            pending_outcome = str(eff["end_outcome"])
        if "require_iff" in eff:
            return f"BLUFF_PASSED ({eff['require_iff']})"
        return "APPLIED"

    # Auto-advance tick slightly to surface initial opening hails (e.g. tick_gte <= 60) if steps don't set tick
    cur_tick = 60

    for step in steps or ():
        if not isinstance(step, dict):
            continue
        act = str(step.get("action") or "").strip().lower()
        if "tick" in step and step["tick"] is not None:
            cur_tick = max(cur_tick, int(step["tick"]))

        if act == "set_iff":
            nm = str(step.get("iff_mode") or "COALITION").strip().upper()
            if nm in VALID_IFF_MODES:
                cur_iff = nm
            if "compromised" in step:
                cur_compromised = bool(step["compromised"])
            transcript.append({"kind": "iff", "tick": cur_tick, "iff_mode": cur_iff, "compromised": cur_compromised})

        elif act == "event":
            ek = str(step.get("kind") or "").strip().lower()
            tid = str(step.get("target_id") or "").strip()
            if ek == "tick":
                cur_tick = max(0, cur_tick + int(step.get("delta_ticks", 600)))
            elif ek == "sensor_ping":
                ping_seen = True
            elif ek == "breach_detected":
                breach_seen = True
            elif ek == "hard_latched":
                any_latched = True
                if tid:
                    latched_berths.add(tid)
                for bid, bcfg in boxes_by_id.items():
                    if bcfg.get("berth_id") and bcfg["berth_id"] == tid and bid not in recovered_boxes:
                        recovered_boxes[bid] = {**copy.deepcopy(bcfg), "method": "dock", "tick": cur_tick}
            elif ek == "tether_attached" and tid:
                tethered_targets.add(tid)
                for bid, bcfg in boxes_by_id.items():
                    if bcfg.get("source_id") == tid and bid not in recovered_boxes:
                        recovered_boxes[bid] = {**copy.deepcopy(bcfg), "method": "tether", "tick": cur_tick}
            elif ek == "range_lte" and tid:
                dist_v = float(step.get("m", 50.0))
                range_map_m[tid] = dist_v
                for bid, bcfg in boxes_by_id.items():
                    if bcfg.get("source_id") == tid and dist_v <= float(bcfg.get("proximity_m", 120.0)) and bid not in recovered_boxes:
                        recovered_boxes[bid] = {**copy.deepcopy(bcfg), "method": "proximity", "tick": cur_tick}
            elif ek == "target_subsystem_disabled" and tid:
                sub_n = str(step.get("subsystem") or "drive_a").strip().lower()
                disabled_subsystems.setdefault(tid, set()).add(sub_n)
            elif ek == "black_box_recovered" and tid in boxes_by_id:
                recovered_boxes[tid] = {**copy.deepcopy(boxes_by_id[tid]), "method": "manual_sim", "tick": cur_tick}
            transcript.append({"kind": "event", "tick": cur_tick, "event": ek, "target_id": tid})

        elif act in ("choose", "timeout"):
            hid = str(step.get("hail_id") or "").strip()
            h = hails_by_id.get(hid)
            if h is None or hid in resolved_hails:
                continue
            choices = h.get("choices") or ()
            chosen = None
            timed_out = act == "timeout"
            if timed_out:
                tc_id = str(h.get("timeout_choice") or (choices[0]["id"] if choices else ""))
                chosen = next((c for c in choices if c["id"] == tc_id), None)
            else:
                want_cid = str(step.get("choice_id") or "").strip()
                chosen = next((c for c in choices if c["id"] == want_cid), None)
            if chosen is None and choices:
                chosen = choices[0]
            cid = chosen["id"] if chosen else "ack"
            resolved_hails[hid] = cid
            verdict = _apply_sim_effects((chosen or {}).get("effects") or {}, hid, cid)
            transcript.append({
                "kind": "hail_resolved",
                "tick": cur_tick,
                "hail_id": hid,
                "sender": h["sender"],
                "hail_text": h["text"],
                "choice_id": cid,
                "choice_label": chosen["label"] if chosen else "(No choices)",
                "timed_out": timed_out,
                "verdict": verdict,
            })

    eligible_hails: list[dict[str, Any]] = []
    blocked_hails: list[dict[str, Any]] = []
    for h in cfg.get("hails") or ():
        hid = h["id"]
        if hid in resolved_hails:
            continue
        reasons = _unmet_reasons(h)
        if not reasons:
            eligible_hails.append(h)
        else:
            blocked_hails.append({"hail_id": hid, "sender": h["sender"], "unmet": reasons})

    return {
        "ok": True,
        "iff_mode": cur_iff,
        "iff_compromised": cur_compromised,
        "tick": cur_tick,
        "reputation": reputation,
        "flags": flags,
        "credits_delta": credits_delta,
        "contact_mutations": contact_mutations,
        "recovered_black_boxes": list(recovered_boxes.values()),
        "resolved_hails": resolved_hails,
        "eligible_hails": eligible_hails,
        "blocked_hails": blocked_hails,
        "pending_outcome": pending_outcome,
        "transcript": transcript,
    }


def _validate_campaign_condition(
    when_raw: Any,
    *,
    ctx_label: str,
    available_flags: dict[str, set[Any]],
    available_boxes: set[str],
    strict_flag_check: bool,
) -> dict[str, Any]:
    if when_raw is None or when_raw == {}:
        return {}
    if not isinstance(when_raw, dict):
        raise ValueError(f"campaign_condition_must_be_object:{ctx_label}")
    allowed_keys = {"flag_set", "reputation_gte", "reputation_lte", "outcome_in", "black_box_recovered"}
    unknown = set(when_raw.keys()) - allowed_keys
    if unknown:
        raise ValueError(f"unknown_campaign_condition_keys:{ctx_label}:{sorted(unknown)}")

    out: dict[str, Any] = {}
    if "flag_set" in when_raw and when_raw["flag_set"] not in (None, "", {}):
        fs = when_raw["flag_set"]
        if isinstance(fs, str):
            fk = validate_identifier(fs, "flag_id")
            if strict_flag_check and not any(bool(v) for v in available_flags.get(fk, set())):
                raise ValueError(f"dead_end_campaign_flag:{ctx_label}:{fk}")
            out["flag_set"] = {fk: True}
        elif isinstance(fs, dict):
            norm_fs: dict[str, Any] = {}
            for fk_raw, fv_raw in fs.items():
                fk = validate_identifier(fk_raw, "flag_id")
                fv = _clean_flag_value(fv_raw)
                if strict_flag_check and fv not in available_flags.get(fk, set()):
                    raise ValueError(f"dead_end_campaign_flag:{ctx_label}:{fk}={fv}")
                norm_fs[fk] = fv
            if norm_fs:
                out["flag_set"] = norm_fs
        else:
            raise ValueError(f"invalid_campaign_flag_set:{ctx_label}")

    for rkey in ("reputation_gte", "reputation_lte"):
        if rkey in when_raw and when_raw[rkey] not in (None, {}):
            rmap = when_raw[rkey]
            if not isinstance(rmap, dict):
                raise ValueError(f"{rkey}_must_be_object:{ctx_label}")
            norm_r: dict[str, int] = {}
            for fac_raw, val_raw in rmap.items():
                fac = str(fac_raw or "").strip().lower()
                if fac not in FACTIONS:
                    raise ValueError(f"unknown_faction_in_campaign_rule:{ctx_label}:{fac}")
                norm_r[fac] = max(-200, min(200, int(val_raw)))
            if norm_r:
                out[rkey] = norm_r

    if "outcome_in" in when_raw and when_raw["outcome_in"] not in (None, "", []):
        raw_outs = when_raw["outcome_in"]
        if isinstance(raw_outs, str):
            raw_outs = [x.strip() for x in raw_outs.split(",") if x.strip()]
        if not isinstance(raw_outs, (list, tuple)):
            raise ValueError(f"outcome_in_must_be_list:{ctx_label}")
        norm_outs: list[str] = []
        for item in raw_outs:
            ou = str(item or "").strip().upper()
            if not ou:
                continue
            norm_outs.append(ou)
        if norm_outs:
            out["outcome_in"] = norm_outs

    if "black_box_recovered" in when_raw and when_raw["black_box_recovered"] not in (None, ""):
        bb = validate_identifier(when_raw["black_box_recovered"], "black_box_id")
        if strict_flag_check and bb not in available_boxes:
            raise ValueError(f"dead_end_campaign_black_box:{ctx_label}:{bb}")
        out["black_box_recovered"] = bb

    return out


def campaign_condition_matches(
    when: dict[str, Any] | None,
    *,
    flags: dict[str, Any] | None = None,
    reputation: dict[str, int] | None = None,
    black_boxes: dict[str, Any] | set[str] | None = None,
    last_outcome: str = "SUCCESS",
) -> bool:
    """Evaluate a normalized campaign transition/ending `when` predicate against ledger state."""
    if not when:
        return True
    fl = flags or {}
    rep = reputation or {}
    bbs = set(black_boxes.keys()) if isinstance(black_boxes, dict) else set(black_boxes or ())
    out_u = str(last_outcome or "SUCCESS").strip().upper()

    if "flag_set" in when:
        fcfg = when["flag_set"]
        if isinstance(fcfg, dict):
            for fk, fv in fcfg.items():
                if fl.get(fk) != fv:
                    return False
        elif not fl.get(str(fcfg)):
            return False

    if "reputation_gte" in when:
        for fac, min_v in when["reputation_gte"].items():
            if int(rep.get(fac, 0)) < int(min_v):
                return False

    if "reputation_lte" in when:
        for fac, max_v in when["reputation_lte"].items():
            if int(rep.get(fac, 0)) > int(max_v):
                return False

    if "outcome_in" in when:
        allowed = [str(x).upper() for x in when["outcome_in"]]
        if allowed and out_u not in allowed:
            return False

    if "black_box_recovered" in when:
        if str(when["black_box_recovered"]) not in bbs:
            return False

    return True


def evaluate_campaign_design(
    campaign_input: dict[str, Any],
    *,
    registry: Any = None,
) -> dict[str, Any]:
    """Validate a multi-mission branching campaign manifest and lint its Act/Mission DAG."""
    if not isinstance(campaign_input, dict):
        raise ValueError("campaign_must_be_object")
    if registry is None:
        from .registry import get_content_registry

        registry = get_content_registry()

    cid = validate_identifier(campaign_input.get("campaign_id"), "campaign_id")
    title = str(campaign_input.get("title") or "").strip()
    if not title or len(title) > 120:
        raise ValueError("invalid_campaign_title")
    subtitle = str(campaign_input.get("subtitle") or "").strip()[:240]
    author = str(campaign_input.get("author") or "Creation Suite").strip()[:80]
    starting_credits = max(0, min(1_000_000, int(campaign_input.get("starting_credits", 500))))

    init_rep_raw = campaign_input.get("initial_reputation") or {}
    if not isinstance(init_rep_raw, dict):
        raise ValueError("campaign_initial_reputation_must_be_object")
    norm_init_rep: dict[str, int] = {}
    for f in FACTIONS:
        norm_init_rep[f] = max(-100, min(100, int(init_rep_raw.get(f, 0))))
    for fk in init_rep_raw:
        if str(fk).strip().lower() not in FACTIONS:
            raise ValueError(f"unknown_faction_in_campaign:{fk}")

    init_flags_raw = campaign_input.get("initial_flags") or {}
    if not isinstance(init_flags_raw, dict):
        raise ValueError("campaign_initial_flags_must_be_object")
    norm_init_flags: dict[str, Any] = {}
    base_flags: dict[str, set[Any]] = {}
    for fk_raw, fv_raw in init_flags_raw.items():
        fk = validate_identifier(fk_raw, "flag_id")
        fv = _clean_flag_value(fv_raw)
        norm_init_flags[fk] = fv
        base_flags.setdefault(fk, set()).add(fv)

    raw_missions = campaign_input.get("missions") or ()
    if not isinstance(raw_missions, (list, tuple)) or len(raw_missions) == 0:
        raise ValueError("campaign_requires_at_least_one_mission")
    if len(raw_missions) > 40:
        raise ValueError("campaign_exceeds_max_40_missions")

    # First pass: validate mission nodes, scenario & hull references, and harvest scenario flags/boxes
    nodes_by_id: dict[str, dict[str, Any]] = {}
    node_order: list[str] = []
    node_produced_flags: dict[str, dict[str, set[Any]]] = {}
    node_produced_boxes: dict[str, set[str]] = {}
    warnings: list[str] = []

    for idx_m, m_raw in enumerate(raw_missions):
        if not isinstance(m_raw, dict):
            raise ValueError(f"campaign_mission_must_be_object:{idx_m}")
        raw_nid = m_raw.get("node_id") or m_raw.get("scenario_id") or f"m{idx_m + 1:02d}"
        nid = validate_identifier(raw_nid, "node_id")
        if nid in nodes_by_id:
            raise ValueError(f"duplicate_campaign_node_id:{nid}")

        scen_id = validate_identifier(m_raw.get("scenario_id"), "scenario_id")
        if not registry.has_scenario(scen_id):
            raise ValueError(f"campaign_unknown_scenario:{nid}:{scen_id}")
        scen_doc = registry.get_scenario(scen_id) or {}

        ships_s = (
            scen_doc.get("ships")
            if isinstance(scen_doc.get("ships"), list) and scen_doc["ships"]
            else ([scen_doc["ship"]] if isinstance(scen_doc.get("ship"), dict) else [])
        )
        scen_def_hull = str((ships_s[0].get("hull_id") if ships_s else "") or "corvette_escort")
        def_hull = validate_identifier(m_raw.get("default_hull") or scen_def_hull, "default_hull")
        if not registry.has_hull(def_hull):
            raise ValueError(f"campaign_unknown_hull:{nid}:{def_hull}")

        act_num = max(1, min(12, int(m_raw.get("act", 1))))
        act_title = str(m_raw.get("act_title") or f"Act {act_num}").strip()[:80]
        m_title = str(m_raw.get("title") or scen_doc.get("title") or scen_id).strip()[:120]
        m_brief = str(
            m_raw.get("brief")
            or scen_doc.get("briefing")
            or (scen_doc.get("narrative") or {}).get("briefing")
            or m_title
        ).strip()[:480]

        # Extract narrative flags & black boxes producible by this scenario
        p_flags: dict[str, set[Any]] = {}
        p_boxes: set[str] = set()
        narr_cfg = scen_doc.get("narrative")
        if isinstance(narr_cfg, dict):
            for fk, fv in (narr_cfg.get("initial_flags") or {}).items():
                p_flags.setdefault(str(fk), set()).add(_clean_flag_value(fv))
            for b in narr_cfg.get("black_boxes") or ():
                if isinstance(b, dict) and b.get("id"):
                    p_boxes.add(str(b["id"]))
            for h in narr_cfg.get("hails") or ():
                for ch in (h.get("choices") or ()) if isinstance(h, dict) else ():
                    eff = (ch.get("effects") or {}) if isinstance(ch, dict) else {}
                    for fk, fv in (eff.get("set_flag") or {}).items():
                        p_flags.setdefault(str(fk), set()).add(_clean_flag_value(fv))
                    for fk, fv in ((eff.get("fail_effects") or {}).get("set_flag") or {}).items():
                        p_flags.setdefault(str(fk), set()).add(_clean_flag_value(fv))
                    for bid in eff.get("unlock_black_box") or ():
                        p_boxes.add(str(bid))

        node_produced_flags[nid] = p_flags
        node_produced_boxes[nid] = p_boxes

        node_entry: dict[str, Any] = {
            "node_id": nid,
            "mission_num": int(m_raw.get("mission_num", idx_m + 1)),
            "act": act_num,
            "act_title": act_title,
            "scenario_id": scen_id,
            "title": m_title,
            "default_hull": def_hull,
            "coop": bool(m_raw.get("coop", len(ships_s) > 1)),
            "brief": m_brief,
            "next_mission_rules": [],
            "default_next_node_id": None,
        }
        nodes_by_id[nid] = node_entry
        node_order.append(nid)

    entry_raw = campaign_input.get("entry_node_id") or node_order[0]
    entry_node_id = validate_identifier(entry_raw, "entry_node_id")
    if entry_node_id not in nodes_by_id:
        raise ValueError(f"campaign_unknown_entry_node:{entry_node_id}")

    # Second pass: wire edges (syntax & target node existence first, before DAG topological flag flow)
    adj: dict[str, list[str]] = {nid: [] for nid in node_order}
    dag_edges: list[dict[str, str]] = []
    raw_rules_by_node: dict[str, list[dict[str, Any]]] = {}

    for idx_m, m_raw in enumerate(raw_missions):
        nid = node_order[idx_m]
        rules_raw = m_raw.get("next_mission_rules") or ()
        if not isinstance(rules_raw, (list, tuple)):
            raise ValueError(f"next_mission_rules_must_be_list:{nid}")
        raw_rules_by_node[nid] = list(rules_raw)

        for r_idx, r_raw in enumerate(rules_raw):
            if not isinstance(r_raw, dict):
                raise ValueError(f"next_mission_rule_must_be_object:{nid}.{r_idx}")
            nxt_raw = str(r_raw.get("next_node_id") or "").strip()
            if not nxt_raw or nxt_raw.upper() == "END":
                nxt_id = "END"
            else:
                nxt_id = validate_identifier(nxt_raw, "next_node_id")
                if nxt_id not in nodes_by_id:
                    raise ValueError(f"campaign_unknown_next_node:{nid}->{nxt_id}")
                adj[nid].append(nxt_id)
            lbl = str(r_raw.get("label") or f"Branch {r_idx + 1}").strip()[:80]
            dag_edges.append({"from": nid, "to": nxt_id, "kind": "conditional", "label": lbl})

        def_nxt_raw = m_raw.get("default_next_node_id")
        if def_nxt_raw is not None and str(def_nxt_raw).strip() and str(def_nxt_raw).strip().upper() != "END":
            def_nxt = validate_identifier(def_nxt_raw, "default_next_node_id")
            if def_nxt not in nodes_by_id:
                raise ValueError(f"campaign_unknown_default_next_node:{nid}->{def_nxt}")
            nodes_by_id[nid]["default_next_node_id"] = def_nxt
            adj[nid].append(def_nxt)
            dag_edges.append({"from": nid, "to": def_nxt, "kind": "default", "label": "default"})
        else:
            nodes_by_id[nid]["default_next_node_id"] = None

    # 3. DAG Cycle detection & Topological Order from entry_node_id
    v_state: dict[str, int] = {}
    topo_rev: list[str] = []

    def _dfs_camp(u: str) -> None:
        st = v_state.get(u, 0)
        if st == 1:
            raise ValueError(f"campaign_cycle_detected:{u}")
        if st == 2:
            return
        v_state[u] = 1
        for nxt in adj.get(u, ()):
            _dfs_camp(nxt)
        v_state[u] = 2
        topo_rev.append(u)

    _dfs_camp(entry_node_id)
    reachable = set(topo_rev)
    orphans = [nid for nid in node_order if nid not in reachable]
    if orphans:
        raise ValueError(f"unreachable_campaign_mission:{orphans[0]}")

    topo_order = list(reversed(topo_rev))

    # 4. Forward dataflow of producible flags & black boxes along reachable DAG paths
    in_flags: dict[str, dict[str, set[Any]]] = {
        nid: {k: set(v) for k, v in base_flags.items()} for nid in node_order
    }
    in_boxes: dict[str, set[str]] = {nid: set() for nid in node_order}
    all_campaign_flags: dict[str, set[Any]] = {k: set(v) for k, v in base_flags.items()}
    all_campaign_boxes: set[str] = set()

    total_branch_rules = 0
    terminal_nodes: list[str] = []

    for nid in topo_order:
        avail_f = {k: set(v) for k, v in in_flags[nid].items()}
        for fk, vals in node_produced_flags[nid].items():
            avail_f.setdefault(fk, set()).update(vals)
            all_campaign_flags.setdefault(fk, set()).update(vals)

        avail_b = set(in_boxes[nid]) | set(node_produced_boxes[nid])
        all_campaign_boxes.update(avail_b)

        # Validate conditional outgoing rules on `nid` against flags/boxes producible up through `nid`!
        norm_rules: list[dict[str, Any]] = []
        has_end_branch = False
        for r_idx, r_raw in enumerate(raw_rules_by_node[nid]):
            when_norm = _validate_campaign_condition(
                r_raw.get("when"),
                ctx_label=f"{nid}.rule[{r_idx}]",
                available_flags=avail_f,
                available_boxes=avail_b,
                strict_flag_check=True,
            )
            nxt_raw = str(r_raw.get("next_node_id") or "").strip()
            nxt_id = "END" if (not nxt_raw or nxt_raw.upper() == "END") else validate_identifier(nxt_raw, "next_node_id")
            if nxt_id == "END":
                has_end_branch = True
            lbl = str(r_raw.get("label") or f"Branch {r_idx + 1}").strip()[:80]
            norm_rules.append({
                "label": lbl,
                "when": when_norm,
                "next_node_id": nxt_id,
            })
            total_branch_rules += 1
        nodes_by_id[nid]["next_mission_rules"] = norm_rules

        if nodes_by_id[nid]["default_next_node_id"] is None and (not norm_rules or has_end_branch):
            terminal_nodes.append(nid)
        elif nodes_by_id[nid]["default_next_node_id"] is None and norm_rules and not has_end_branch:
            warnings.append(
                f"Mission '{nid}' has conditional next_mission_rules without a default_next_node_id (unmatched outcomes end the campaign)."
            )
            terminal_nodes.append(nid)

        for nxt in adj[nid]:
            for fk, vals in avail_f.items():
                in_flags[nxt].setdefault(fk, set()).update(vals)
            in_boxes[nxt].update(avail_b)

    if not terminal_nodes:
        raise ValueError("no_terminal_mission_in_campaign")

    # 5. Validate campaign endings against total campaign producible flags/boxes
    raw_endings = campaign_input.get("endings") or ()
    if not isinstance(raw_endings, (list, tuple)):
        raise ValueError("campaign_endings_must_be_list")
    norm_endings: list[dict[str, Any]] = []
    seen_eids: set[str] = set()
    for idx_e, e_raw in enumerate(raw_endings):
        if not isinstance(e_raw, dict):
            raise ValueError(f"campaign_ending_must_be_object:{idx_e}")
        eid = str(e_raw.get("ending_id") or f"ENDING_{idx_e + 1}").strip().upper()
        if not eid or len(eid) > 64:
            raise ValueError(f"invalid_ending_id:{idx_e}")
        if eid in seen_eids:
            raise ValueError(f"duplicate_ending_id:{eid}")
        seen_eids.add(eid)
        etitle = str(e_raw.get("title") or eid).strip()[:120]
        esum = str(e_raw.get("summary") or "").strip()[:480]
        ewhen = _validate_campaign_condition(
            e_raw.get("when"),
            ctx_label=f"ending.{eid}",
            available_flags=all_campaign_flags,
            available_boxes=all_campaign_boxes,
            strict_flag_check=True,
        )
        norm_endings.append({
            "ending_id": eid,
            "title": etitle,
            "summary": esum,
            "when": ewhen,
        })

    if not norm_endings:
        norm_endings.append({
            "ending_id": "CAMPAIGN_COMPLETE",
            "title": "Campaign Complete",
            "summary": "All assigned sorties concluded.",
            "when": {},
        })

    acts = sorted({int(nodes_by_id[nid]["act"]) for nid in node_order})
    resolved = {
        "campaign_id": cid,
        "title": title,
        "subtitle": subtitle,
        "author": author,
        "starting_credits": starting_credits,
        "initial_reputation": norm_init_rep,
        "initial_flags": norm_init_flags,
        "entry_node_id": entry_node_id,
        "missions": [nodes_by_id[nid] for nid in node_order],
        "endings": norm_endings,
    }
    metrics = {
        "campaign_id": cid,
        "mission_count": len(node_order),
        "act_count": len(acts),
        "branch_rule_count": total_branch_rules,
        "ending_count": len(norm_endings),
        "terminal_nodes": terminal_nodes,
        "producible_flags": {k: sorted(str(x) for x in v) for k, v in sorted(all_campaign_flags.items())},
        "producible_black_boxes": sorted(all_campaign_boxes),
        "dag_edges": dag_edges,
    }
    return {
        "valid": True,
        "resolved": resolved,
        "metrics": metrics,
        "warnings": warnings,
    }


def build_preset_story(kind: str, mission_id: str = "custom_story_01") -> dict[str, Any]:
    """Return a clean, linter-certified starter `narrative` graph for the Story Editor."""
    mid = validate_identifier(mission_id, "mission_id")
    k = str(kind or "smuggler_inspection").strip().lower()

    if k == "distress_blackbox":
        return {
            "mission_id": mid,
            "briefing": "Investigate an automated SOS transponder in the Belt, recover the flight recorder black box, and decide who receives the telemetry.",
            "initial_reputation": {"tycho_union": 5, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0},
            "initial_flags": {},
            "black_boxes": [
                {
                    "id": "bb_derelict_vault",
                    "title": "Courier Vault Recorder",
                    "summary": "Encrypted reactor scram log revealing an unmarked patrol ambush.",
                    "proximity_m": 160.0,
                }
            ],
            "hails": [
                {
                    "id": "sos_opening_beacon",
                    "sender": "AUTOMATED DISTRESS RELAY",
                    "faction": "tycho_union",
                    "text": "MAYDAY — Hull pressure lost. Flight recorder core armed for proximity or comms dump.",
                    "trigger": {"tick_gte": 20},
                    "timeout_ticks": 2700,
                    "timeout_choice": "extract_recorder",
                    "choices": [
                        {
                            "id": "extract_recorder",
                            "label": "Download flight recorder telemetry & log Tycho salvage claim",
                            "effects": {
                                "unlock_black_box": ["bb_derelict_vault"],
                                "set_flag": {"vault_downloaded": True},
                                "reputation": {"tycho_union": 8},
                            },
                        },
                        {
                            "id": "purge_transponder",
                            "label": "Scrub transponder logs for Syndicate broker fee (+250 cr)",
                            "effects": {
                                "grant_credits": 250,
                                "set_flag": {"logs_scrubbed": True},
                                "reputation": {"pallas_syndicate": 10, "tycho_union": -8},
                            },
                        },
                    ],
                },
                {
                    "id": "cutter_followup_hail",
                    "sender": "COALITION PATROL CUTTER",
                    "faction": "coalition_navy",
                    "text": "Unidentified vessel near derelict beacon — transmit recovered recorder hash immediately.",
                    "trigger": {
                        "after_hail": {"hail_id": "sos_opening_beacon", "choice_id": "extract_recorder"},
                        "flag_set": {"vault_downloaded": True},
                    },
                    "timeout_ticks": 2700,
                    "timeout_choice": "share_with_coalition",
                    "choices": [
                        {
                            "id": "share_with_coalition",
                            "label": "Transmit verified copy to Coalition & Tycho (+Coalition +Tycho)",
                            "effects": {
                                "reputation": {"coalition_navy": 10, "tycho_union": 4},
                                "set_flag": {"joint_disclosure": True},
                            },
                        },
                        {
                            "id": "withhold_for_union",
                            "label": "Assert exclusive Tycho Union salvage jurisdiction",
                            "effects": {
                                "reputation": {"tycho_union": 10, "coalition_navy": -8},
                                "set_flag": {"union_exclusive": True},
                            },
                        },
                    ],
                },
            ],
        }

    if k == "multi_stage_parley":
        return {
            "mission_id": mid,
            "briefing": "Run an active LIDAR sweep to unmask the shadow picket, then negotiate safe corridor passage or commit to combat.",
            "initial_reputation": {"tycho_union": 0, "ceres_combine": 5, "pallas_syndicate": 0, "coalition_navy": 0},
            "initial_flags": {},
            "black_boxes": [],
            "hails": [
                {
                    "id": "watch_opening_advisory",
                    "sender": "CIC WATCH OFFICER",
                    "faction": "ceres_combine",
                    "text": "Passive IR sees cold baffle ghosts ahead. Pulse active LIDAR [PING] to unmask their firing range before hailing.",
                    "trigger": {"tick_gte": 15},
                    "timeout_ticks": 2400,
                    "timeout_choice": "ack_sweep",
                    "choices": [
                        {
                            "id": "ack_sweep",
                            "label": "Copy — preparing active LIDAR sweep",
                            "effects": {"set_flag": {"sweep_ordered": True}},
                        }
                    ],
                },
                {
                    "id": "shadow_leader_parley",
                    "sender": "SHADOW PICKET ACTUAL",
                    "faction": "pallas_syndicate",
                    "text": "Bold LIDAR ping, captain. Pay the lane toll or clear our asteroid sector.",
                    "trigger": {
                        "after_hail": "watch_opening_advisory",
                        "sensor_ping": True,
                    },
                    "timeout_ticks": 2700,
                    "timeout_choice": "refuse_toll",
                    "choices": [
                        {
                            "id": "pay_lane_toll",
                            "label": "Transfer 150 cr transit bond for non-interference",
                            "effects": {
                                "grant_credits": -150,
                                "reputation": {"pallas_syndicate": 8, "ceres_combine": -4},
                                "set_flag": {"corridor_bought": True},
                            },
                        },
                        {
                            "id": "refuse_toll",
                            "label": "Refuse extortion — arm PDCs and hold Combine charter course",
                            "effects": {
                                "reputation": {"ceres_combine": 10, "pallas_syndicate": -12},
                                "set_flag": {"corridor_contested": True},
                            },
                        },
                    ],
                },
            ],
        }

    # Default: smuggler_inspection (with require_iff MERCHANT bluff check + follow-up hail)
    return {
        "mission_id": mid,
        "briefing": "Switch transponder to civilian MERCHANT before answering the blockade challenge, or burn dark past the patrol.",
        "initial_reputation": {"tycho_union": 0, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0},
        "initial_flags": {},
        "black_boxes": [
            {
                "id": "bb_lane_cipher",
                "title": "Blockade Schedule Cipher",
                "summary": "Patrol rotation timetable cached inside the relay buoy.",
                "proximity_m": 150.0,
            }
        ],
        "hails": [
            {
                "id": "picket_iff_challenge",
                "sender": "BLOCKADE FRIGATE",
                "faction": "coalition_navy",
                "text": "Inbound vessel: broadcast valid MERCHANT cargo transponder within 45 seconds or we lock weapons.",
                "trigger": {"tick_gte": 20},
                "timeout_ticks": 2700,
                "timeout_choice": "transmit_merchant_iff",
                "choices": [
                    {
                        "id": "transmit_merchant_iff",
                        "label": "Transmit civilian MERCHANT manifest (requires MERCHANT IFF)",
                        "effects": {
                            "require_iff": "MERCHANT",
                            "reputation": {"coalition_navy": 6, "tycho_union": 4},
                            "set_flag": {"inspection_cleared": True},
                            "unlock_black_box": ["bb_lane_cipher"],
                            "fail_effects": {
                                "reputation": {"coalition_navy": -15},
                                "set_flag": {"bluff_exposed": True},
                                "alert": {
                                    "severity": "CRITICAL",
                                    "text": "Transponder mismatch — blockade frigate classifying hull hostile!",
                                },
                            },
                        },
                    },
                    {
                        "id": "cut_transponder_run",
                        "label": "Go DARK and break blockade at full burn",
                        "effects": {
                            "reputation": {"coalition_navy": -10, "pallas_syndicate": 8},
                            "set_flag": {"ran_blockade": True},
                        },
                    },
                ],
            },
            {
                "id": "berth_clearance_confirm",
                "sender": "TYCHO TRAFFIC CONTROL",
                "faction": "tycho_union",
                "text": "Clean spoof, captain. Berth approach corridor green — bring her in gently.",
                "trigger": {
                    "after_hail": {"hail_id": "picket_iff_challenge", "choice_id": "transmit_merchant_iff"},
                    "flag_set": {"inspection_cleared": True},
                },
                "timeout_ticks": 2400,
                "timeout_choice": "ack_berth",
                "choices": [
                    {
                        "id": "ack_berth",
                        "label": "Copy Traffic Control — commencing terminal approach",
                        "effects": {"reputation": {"tycho_union": 4}, "set_flag": {"approach_logged": True}},
                    }
                ],
            },
        ],
    }


def build_preset_campaign(kind: str, campaign_id: str = "custom_belt_arc_01") -> dict[str, Any]:
    """Return a clean, DAG-certified branching multi-mission campaign manifest."""
    cid = validate_identifier(campaign_id, "campaign_id")
    k = str(kind or "three_act_branching").strip().lower()

    if k == "coop_squadron_arc":
        return {
            "campaign_id": cid,
            "title": "Divided Ring · Squadron Arc",
            "subtitle": "3-Mission Co-Op & Fleet Command Mini-Campaign",
            "author": "Creation Suite",
            "starting_credits": 800,
            "initial_reputation": {"tycho_union": 5, "ceres_combine": 5, "pallas_syndicate": 0, "coalition_navy": 0},
            "initial_flags": {},
            "entry_node_id": "act1_umbilical",
            "missions": [
                {
                    "node_id": "act1_umbilical",
                    "mission_num": 1,
                    "act": 1,
                    "act_title": "Lifeline",
                    "scenario_id": "campaign_m07",
                    "title": "Two Hulls, One Wire",
                    "default_hull": "corvette_escort",
                    "coop": True,
                    "brief": "Screen the tug under PDC fire while transferring propellant to Courier Halcyon.",
                    "next_mission_rules": [],
                    "default_next_node_id": "act2_ring_siege",
                },
                {
                    "node_id": "act2_ring_siege",
                    "mission_num": 2,
                    "act": 2,
                    "act_title": "Alignment",
                    "scenario_id": "campaign_m08",
                    "title": "Ring Siege",
                    "default_hull": "corvette_escort",
                    "coop": True,
                    "brief": "Defend Ceres Ring Station and commit your squadron to Tycho Union or Ceres Combine.",
                    "next_mission_rules": [],
                    "default_next_node_id": "act3_perihelion",
                },
                {
                    "node_id": "act3_perihelion",
                    "mission_num": 3,
                    "act": 3,
                    "act_title": "Finale",
                    "scenario_id": "campaign_m14",
                    "title": "Perihelion Fracture",
                    "default_hull": "corvette_escort",
                    "coop": True,
                    "brief": "Lead the three-ship Belt coalition against flagship Iron Crown.",
                    "next_mission_rules": [],
                    "default_next_node_id": None,
                },
            ],
            "endings": [
                {
                    "ending_id": "FREE_BELT_ACCORD",
                    "title": "Free Belt Accord",
                    "summary": "Tycho Union and Ceres Combine ratify a joint orbital defense charter.",
                    "when": {"flag_set": {"pact_tycho_union": True}},
                },
                {
                    "ending_id": "PYRRHIC_VICTORY",
                    "title": "Hard-Won Ceasefire",
                    "summary": "Iron Crown is broken, leaving an uneasy armistice across the Ring.",
                    "when": {},
                },
            ],
        }

    # Default: 4-node branching Act I -> Act II (Stealth vs Assault branch!) -> Act III Finale
    return {
        "campaign_id": cid,
        "title": "Shadows Over Pallas",
        "subtitle": "Branching 3-Act Belt Story Arc (Stealth Bluff vs Direct Assault)",
        "author": "Creation Suite",
        "starting_credits": 650,
        "initial_reputation": {"tycho_union": 4, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0},
        "initial_flags": {},
        "entry_node_id": "act1_silent_lane",
        "missions": [
            {
                "node_id": "act1_silent_lane",
                "mission_num": 1,
                "act": 1,
                "act_title": "False Transponders",
                "scenario_id": "campaign_m04",
                "title": "Silent Freight",
                "default_hull": "kestrel_recon",
                "coop": False,
                "brief": "Slip past the Pallas Syndicate picket under MERCHANT IFF or fight through the blockade.",
                "next_mission_rules": [
                    {
                        "label": "Cover Intact -> Shadow Hunt",
                        "when": {"flag_set": {"passed_inspection": True}},
                        "next_node_id": "act2a_sniper_hunt",
                    }
                ],
                "default_next_node_id": "act2b_pallas_breakout",
            },
            {
                "node_id": "act2a_sniper_hunt",
                "mission_num": 2,
                "act": 2,
                "act_title": "Covert Vector",
                "scenario_id": "campaign_m06",
                "title": "Long Shot at Dawn",
                "default_hull": "corvette_escort",
                "coop": False,
                "brief": "With your cover intact, triangulate the occluded railgun sniper behind Vesta.",
                "next_mission_rules": [],
                "default_next_node_id": "act3_salvage_climax",
            },
            {
                "node_id": "act2b_pallas_breakout",
                "mission_num": 2,
                "act": 2,
                "act_title": "Hot Pursuit",
                "scenario_id": "campaign_m05",
                "title": "Ash on Pallas",
                "default_hull": "corvette_escort",
                "coop": False,
                "brief": "Your transponder clash alerted Pallas patrols — break the inspection trap under high-G burn.",
                "next_mission_rules": [],
                "default_next_node_id": "act3_salvage_climax",
            },
            {
                "node_id": "act3_salvage_climax",
                "mission_num": 3,
                "act": 3,
                "act_title": "Vault Evidence",
                "scenario_id": "campaign_m10",
                "title": "Salvage Rights",
                "default_hull": "corvette_escort",
                "coop": True,
                "brief": "Extract Gunship Hulk #04's vault core to expose the ordnance broker conspiracy.",
                "next_mission_rules": [],
                "default_next_node_id": None,
            },
        ],
        "endings": [
            {
                "ending_id": "GHOST_OF_THE_BELT",
                "title": "Ghost of the Belt",
                "summary": "You slipped every picket unseen and delivered unassailable Tycho salvage proof.",
                "when": {
                    "flag_set": {"passed_inspection": True, "m10_contested": True},
                },
            },
            {
                "ending_id": "COALITION_ACCORD",
                "title": "Joint Custody Accord",
                "summary": "Naval investigators and Belt unions co-sign the recovered gunship vault.",
                "when": {
                    "flag_set": {"m10_joint_custody": True},
                },
            },
            {
                "ending_id": "IRON_SURVIVOR",
                "title": "Iron Survivor",
                "summary": "Through railgun fire and hard burns, your crew brought the truth back alive.",
                "when": {},
            },
        ],
    }


__all__ = [
    "STOCK_CAMPAIGN_IDS",
    "VALID_ALERT_SEVERITIES",
    "VALID_CAMPAIGN_OUTCOMES",
    "build_preset_campaign",
    "build_preset_story",
    "campaign_condition_matches",
    "evaluate_campaign_design",
    "evaluate_narrative_design",
    "simulate_narrative_walkthrough",
]
