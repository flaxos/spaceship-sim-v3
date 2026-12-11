"""Stdlib-only advisory natural-language translator boundary (never mutates ticks or authority)."""
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

from .assist import ASSIST_MODES
from .hulls import VALID_LOADOUTS
from .policy import VALID_POLICIES
from .sector import VALID_CRUISE_RATES, VALID_SERVICES
from .shipos import build_plan_from_actions, parse_phrase
from .standby import ENG_POLICIES
from .theater import VALID_THEATER_SECTORS

VALID_NL_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1")


def summarize_bridge_context(snap):
    """Build a strictly fogged read-only context dictionary for advisory phrasing models."""
    visible_tracks = {}
    for tid, tr in snap.get("tracks", {}).items():
        if not tr.get("lost"):
            visible_tracks[tid] = {
                "kind": tr.get("kind"),
                "hostile": bool(tr.get("hostile", False)),
                "lock_quality": tr.get("lock_quality"),
                "range_m": tr.get("range_m"),
            }
    subsystems = {}
    for k, v in (snap.get("subsystems") or {}).items():
        if isinstance(v, dict):
            subsystems[k] = {"status": v.get("status"), "health": v.get("health")}
    unread_alerts = [
        {"id": a.get("id"), "severity": a.get("severity"), "code": a.get("code"), "text": a.get("text")}
        for a in (snap.get("alerts") or [])
        if isinstance(a, dict) and not a.get("acked")
    ][-4:]
    return {
        "ship_id": snap.get("ship_id"),
        "hull_id": snap.get("hull_id"),
        "loadout_id": snap.get("loadout_id", "standard"),
        "sector_id": snap.get("sector_id", snap.get("fixture")),
        "theater_enabled": bool(snap.get("theater_enabled", False)),
        "credits": int(snap.get("credits", 0)),
        "cargo_kg": float(snap.get("cargo_kg", 0.0)),
        "cargo_cap_kg": float(snap.get("cargo_cap_kg", 200.0)),
        "transit_gates": list(snap.get("transit_gates", ())),
        "faction": snap.get("faction"),
        "held_seats": list(snap.get("held_seats", ())),
        "enabled_seats": list(snap.get("enabled_seats", ())),
        "reactor_cap": snap.get("reactor_cap"),
        "drive_temp_k": snap.get("drive_temp_k"),
        "radiator_deployed": snap.get("radiator_deployed"),
        "radiator_mode": snap.get("radiator_mode"),
        "sensor_mode": snap.get("sensor_mode"),
        "policy": snap.get("policy"),
        "eng_policy": snap.get("eng_policy"),
        "dock_state": snap.get("dock_state"),
        "cruise_rate": snap.get("cruise_rate"),
        "berth_ids": list(snap.get("berth_ids", ())),
        "subsystems": subsystems,
        "compartments": snap.get("compartments", {}),
        "active_patch": snap.get("active_patch"),
        "crew_stress": snap.get("crew_stress"),
        "g_loc_active": bool(snap.get("g_loc_active", False)),
        "juice_doses": snap.get("juice_doses"),
        "juice_active": bool(snap.get("juice_active", False)),
        "stim_load": snap.get("stim_load"),
        "railgun_ammo": snap.get("railgun_ammo"),
        "torpedo_ammo": snap.get("torpedo_ammo"),
        "cm_ammo": snap.get("cm_ammo"),
        "pdc_mode": snap.get("pdc_mode"),
        "pdc_status": snap.get("pdc_status"),
        "jammer_enabled": bool(snap.get("jammer_enabled", False)),
        "iff_mode": snap.get("iff_mode"),
        "comms_delay": bool(snap.get("comms_delay", False)),
        "pending_comms_count": len(snap.get("pending_comms", ())),
        "fleet_ids": list(snap.get("fleet_ids", ())),
        "fleet_order": snap.get("fleet_order"),
        "alert_condition": snap.get("alert_condition", "GREEN"),
        "dc_priority_deck": snap.get("dc_priority_deck"),
        "watch_officers": snap.get("watch_officers", {}),
        "unread_alerts": unread_alerts,
        "tracks": visible_tracks,
    }


def _extract_json_array(raw):
    """Extract a JSON list (or {'actions': [...]}) cleanly from raw model text or object."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("actions"), list):
        return raw["actions"]
    if not isinstance(raw, str):
        raise ValueError("invalid_nl_bridge_json")
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except ValueError as err:
        raise ValueError("invalid_nl_bridge_json") from err
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict) and isinstance(parsed.get("actions"), list):
        return parsed["actions"]
    raise ValueError("invalid_nl_bridge_json")


class HttpJsonTranslator:
    """Opt-in stdlib HTTP translator for local Ollama (/api/chat) or OpenAI (/v1/chat/completions) servers."""

    advisor_name = "nl_bridge"
    SYSTEM_PROMPT = (
        "Translate ship bridge intent into a JSON array of 1..8 actions using ONLY allowed kinds: "
        "engineering (action=reactor_cap|bus_split|radiator_mode|radiator_deploy|bank_state|breaker|overdrive|field_patch|vent_comp|hatch_seal|dc_send|inject_juice), "
        "ops (action=sensor_mode|sensor_ping|target_subsystem|set_policy|fire_forward|launch_countermeasure|launch_torpedo|fleet_order|set_pdc_mode|set_jammer|set_iff), eng_policy, service, "
        "cruise_skip, cut, assist (mode=HOLD_ATTITUDE|KILL_VELOCITY|GOTO_TARGET|DOCK_ALIGN|FLIP_RETROGRADE|ALIGN_TARGET|ORBIT_HOLD), "
        "fire, sas, dock_latch, undock. Output strict JSON array with no prose."
    )

    def __init__(self, endpoint, *, model=None, timeout_s=3.0, allow_remote=False):
        parsed = urllib.parse.urlparse(str(endpoint))
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("invalid_nl_bridge_endpoint")
        if not allow_remote and parsed.hostname.lower() not in VALID_NL_LOOPBACK_HOSTS:
            raise ValueError("unsafe_nl_bridge_remote_endpoint")
        if not math.isfinite(float(timeout_s)) or float(timeout_s) <= 0.0:
            raise ValueError("invalid_nl_bridge_timeout")
        self.endpoint = str(endpoint)
        self.model = str(model or "llama3.2")
        self.timeout_s = float(timeout_s)
        self.allow_remote = bool(allow_remote)

    def __call__(self, prompt, context):
        path = urllib.parse.urlparse(self.endpoint).path.lower()
        user_msg = json.dumps({"prompt": prompt, "context": context}, separators=(",", ":"))
        if "/api/chat" in path:
            payload = {
                "model": self.model,
                "stream": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
            }
        else:
            payload = {
                "model": self.model,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
            }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                body = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise ValueError("nl_bridge_http_error") from err
        try:
            parsed = json.loads(body)
        except ValueError as err:
            raise ValueError("invalid_nl_bridge_json") from err
        if isinstance(parsed, dict):
            if isinstance(parsed.get("message"), dict) and "content" in parsed["message"]:
                return _extract_json_array(parsed["message"]["content"])
            if "response" in parsed:
                return _extract_json_array(parsed["response"])
            choices = parsed.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                msg = choices[0].get("message", {})
                if isinstance(msg, dict) and "content" in msg:
                    return _extract_json_array(msg["content"])
        return _extract_json_array(parsed)

ALLOWED_DRAFT_KINDS = frozenset({
    "engineering",
    "ops",
    "eng_policy",
    "service",
    "loadout",
    "theater_jump",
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
    "theater_jump": "helm",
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
            if action not in (
                "reactor_cap", "bus_split", "radiator_mode", "radiator_deploy",
                "bank_state", "breaker", "overdrive", "field_patch",
                "vent_comp", "hatch_seal", "dc_send", "inject_juice",
            ):
                raise ValueError(f"unsafe_nl_bridge_action:engineering.{action}")
            if action == "inject_juice":
                entry["required_seat"] = None
            if action == "reactor_cap":
                frac = params.get("fraction")
                if type(frac) not in (int, float) or not math.isfinite(frac) or not 0.0 <= float(frac) <= 1.0:
                    raise ValueError("invalid_nl_bridge_fraction")
            entry["action"] = action
        elif kind == "ops":
            action = item.get("action")
            if action not in (
                "sensor_mode", "sensor_ping", "target_subsystem", "set_policy",
                "fire_forward", "launch_countermeasure", "launch_torpedo", "fleet_order",
                "set_pdc_mode", "set_jammer", "set_iff",
            ):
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
        elif kind == "loadout":
            if str(params.get("loadout_id", "")).lower() not in VALID_LOADOUTS:
                raise ValueError("invalid_nl_bridge_loadout")
        elif kind == "theater_jump":
            if str(params.get("sector_id", "")).lower() not in VALID_THEATER_SECTORS:
                raise ValueError("invalid_nl_bridge_sector")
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
    advisor = getattr(translator, "advisor_name", "nl_bridge")
    raw = translator(prompt.strip(), dict(context or {}))
    actions = validate_translator_actions(raw)
    return build_plan_from_actions(draft_id, prompt, actions, held_seats, systems, advisor=advisor)


def create_nl_translator(
    *,
    provider="http",
    endpoint=None,
    model=None,
    timeout_s=3.0,
    allow_remote=False,
    backend="gemini",
    litert_model_path=None,
    vertex=False,
    project=None,
    location=None,
):
    """Instantiate an opt-in off-tick advisory translator cleanly."""
    prov = str(provider).lower()
    if prov == "http":
        if not endpoint:
            return None
        return HttpJsonTranslator(endpoint, model=model, timeout_s=timeout_s, allow_remote=allow_remote)
    if prov == "antigravity":
        from .agy_bridge import AntigravityTranslator

        return AntigravityTranslator(
            backend=backend,
            model=model,
            endpoint=endpoint,
            litert_model_path=litert_model_path,
            vertex=vertex,
            project=project,
            location=location,
            timeout_s=timeout_s,
            allow_remote=allow_remote,
        )
    raise ValueError(f"unknown_nl_provider:{provider}")
