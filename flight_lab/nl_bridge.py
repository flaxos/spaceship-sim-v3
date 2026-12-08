"""Stdlib-only advisory natural-language translator boundary (never mutates ticks or authority)."""
import math

from .assist import ASSIST_MODES
from .policy import VALID_POLICIES
from .sector import VALID_CRUISE_RATES, VALID_SERVICES
from .shipos import build_plan_from_actions, parse_phrase
from .standby import ENG_POLICIES

ALLOWED_DRAFT_KINDS = frozenset({
    "engineering",
    "ops",
    "eng_policy",
    "service",
    "cruise_skip",
    "cut",
    "assist",
    "fire",
    "sas",
    "dock_latch",
    "undock",
})

SEAT_FOR_KIND = {
    "engineering": "engineering",
    "ops": "ops",
    "assist": "helm",
    "cut": "helm",
    "fire": "helm",
    "sas": "helm",
    "cruise_skip": "helm",
    "dock_latch": "helm",
    "undock": "helm",
}


def validate_translator_actions(raw_actions):
    """Strictly validate advisory translator output before presenting a draft plan."""
    if not isinstance(raw_actions, list) or not raw_actions or len(raw_actions) > 8:
        raise ValueError("invalid_nl_bridge_output")
    validated = []
    for item in raw_actions:
        if not isinstance(item, dict):
            raise ValueError("invalid_nl_bridge_output")
        kind = item.get("kind")
        if kind not in ALLOWED_DRAFT_KINDS:
            raise ValueError(f"unsafe_nl_bridge_action:{kind}")
        params = item.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("invalid_nl_bridge_params")
        entry = {
            "kind": kind,
            "params": dict(params),
            "required_seat": SEAT_FOR_KIND.get(kind),
            "summary": str(item.get("summary") or kind)[:80],
        }
        if kind == "engineering":
            action = item.get("action")
            if action not in ("reactor_cap", "bus_split", "radiator_mode", "radiator_deploy", "bank_state", "breaker", "overdrive"):
                raise ValueError(f"unsafe_nl_bridge_action:engineering.{action}")
            if action == "reactor_cap":
                frac = params.get("fraction")
                if type(frac) not in (int, float) or not math.isfinite(frac) or not 0.0 <= float(frac) <= 1.0:
                    raise ValueError("invalid_nl_bridge_fraction")
            entry["action"] = action
        elif kind == "ops":
            action = item.get("action")
            if action not in ("sensor_mode", "set_policy", "fire_forward", "launch_countermeasure"):
                raise ValueError(f"unsafe_nl_bridge_action:ops.{action}")
            if action == "set_policy" and str(params.get("policy", "")).upper() not in VALID_POLICIES:
                raise ValueError("invalid_nl_bridge_policy")
            entry["action"] = action
        elif kind == "assist":
            mode = str(params.get("mode", "")).upper()
            if mode not in ASSIST_MODES or mode == "MANUAL":
                raise ValueError("invalid_nl_bridge_assist")
        elif kind == "eng_policy":
            if str(params.get("policy", "")).upper() not in ENG_POLICIES:
                raise ValueError("invalid_nl_bridge_standby")
        elif kind == "service":
            if str(params.get("action", "")).lower() not in VALID_SERVICES:
                raise ValueError("invalid_nl_bridge_service")
        elif kind == "cruise_skip":
            rt = params.get("rate")
            if type(rt) is not int or rt not in VALID_CRUISE_RATES:
                raise ValueError("invalid_nl_bridge_cruise_rate")
        elif kind == "sas":
            if not isinstance(params.get("enabled"), bool):
                raise ValueError("invalid_nl_bridge_sas")
        validated.append(entry)
    return validated


def translate_intent(draft_id, prompt, held_seats, systems, *, context=None, translator=None):
    """Compile natural phrasing into an unexecuted confirmation draft plan.

    An optional external local-LLM translator callable receives only read-only context and
    must emit structured actions that pass `validate_translator_actions`; the simulation never
    executes translator output without explicit confirmation (`phrase_confirm`).
    """
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 256:
        raise ValueError("invalid_phrase_length")
    if translator is None:
        actions = parse_phrase(prompt)
        return build_plan_from_actions(draft_id, prompt, actions, held_seats, systems, advisor="deterministic")
    raw = translator(prompt.strip(), dict(context or {}))
    actions = validate_translator_actions(raw)
    return build_plan_from_actions(draft_id, prompt, actions, held_seats, systems, advisor="nl_bridge")
