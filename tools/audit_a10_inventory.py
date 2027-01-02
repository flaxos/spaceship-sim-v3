"""A10.0 Read-Only Surface Inventory & Handler Audit Tool.

Catalogues every player-facing Web, Native Godot Desktop, Android Companion,
ShipOS Terminal, Tutorial, and Authored Story surface against the live
authoritative Python PU at baseline `main`, and verifies zero drift between
`docs/persistent/a10_inventory/surface_inventory.json` and the repository.

Usage:
    python3 -m tools.audit_a10_inventory --generate
    python3 -m tools.audit_a10_inventory --verify
"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = ROOT / "docs" / "persistent" / "a10_inventory" / "surface_inventory.json"

WEB_PAGES = [
    "web_cockpit/universe.html",
    "web_cockpit/index.html",
    "web_cockpit/helm.html",
    "web_cockpit/engineering.html",
    "web_cockpit/ops.html",
    "web_cockpit/command.html",
    "web_cockpit/tactical.html",
    "web_cockpit/term.html",
    "web_cockpit/studio.html",
    "web_cockpit/creator.html",
]

GODOT_DESKTOP_PANELS = [
    "cockpit/menu/main_menu.gd",
    "cockpit/menu/settings_panel.gd",
    "cockpit/menu/drydock_hangar.gd",
    "cockpit/menu/hotas_wizard.gd",
    "cockpit/menu/creation_suite_workspace.gd",
    "cockpit/helm.gd",
    "cockpit/instruments.gd",
    "cockpit/orbital_transfer_panel.gd",
    "cockpit/engineering_panel.gd",
    "cockpit/ops_panel.gd",
    "cockpit/command_panel.gd",
    "cockpit/tactical_panel.gd",
    "cockpit/comms_panel.gd",
    "cockpit/shipos_panel.gd",
    "cockpit/cic_holotable_overlay.gd",
    "cockpit/uat_checklist_drawer.gd",
    "cockpit/uat_feedback_overlay.gd",
]

GODOT_MOBILE_PANELS = [
    "cockpit/mobile_pu_hud.gd",
    "cockpit/mobile_flight_pad.gd",
]

TUTORIAL_AND_STORY_SURFACES = [
    ("tutorial_scenario", "data/scenarios/shakedown_00.json"),
    ("tutorial_scenario", "data/scenarios/tutorial_01.json"),
    ("tutorial_ui", "cockpit/training_guidance.gd"),
    ("tutorial_ui", "cockpit/contextual_guide.gd"),
    ("tutorial_ui", "cockpit/cic_lesson_spotlight.gd"),
    ("career_opener", "flight_lab/universe/career_opener.py"),
    ("authored_journey", "flight_lab/universe/last_shift.py"),
    ("authored_journey", "flight_lab/universe/quiet_lantern.py"),
    ("authored_journey", "flight_lab/universe/bread_and_water.py"),
    ("encounter_catalogue", "flight_lab/universe/civilian_encounters.json"),
]

# Authoritative Ceres pilot handler & evidence map (Hesper freight + Meridian passengers).
CERES_PILOT_MATRIX: list[dict[str, Any]] = [
    {
        "string_key": "nav.connection_settings",
        "journey": "shared_connect",
        "web_id": "puOpenAuthModalBtn",
        "current_text": "ACCOUNT & RECONNECT…",
        "godot_equivalent": "Connect / PuMobileConnectBtn",
        "visible_role": "ALL",
        "endpoint_or_command": "GET /api/v2/hello; WS /ws/v2/stream; POST /api/v2/invites/redeem",
        "real_effect": "Opens connection modal to store Bearer token, redeem invite code, reconnect stream, or sign out.",
        "success_evidence": "GET /api/v2/hello returns 200 with account role and ship grants; WS snapshot age resets to 0 s.",
        "refusal_reasons": ["401 invalid or missing token", "409 invalid or consumed invite code"],
        "timeout_or_stale_behavior": "Marks link Stale · Age Xs when WS heartbeat stalls; explicit Reconnect without silent credential loss.",
        "disabled_condition": "Never disabled; token field stays masked and is never logged or echoed.",
        "classification": "copy_only",
        "target_ste300": "Connection settings / Save access token / Reconnect",
    },
    {
        "string_key": "flight.ship_select",
        "journey": "shared_bridge",
        "web_id": "puShipSelect",
        "current_text": "(vessel dropdown)",
        "godot_equivalent": "Orbital Ship OptionButton / Mobile Ship Switcher",
        "visible_role": "ALL",
        "endpoint_or_command": "Client view switch + GET /api/v2/ships/{id} / WS subscription",
        "real_effect": "Changes active viewed vessel (e.g. Hesper 01 or Meridian) without issuing ship commands.",
        "success_evidence": "Top header, orbital plot, cargo/passenger manifest, and seat role update to selected ship.",
        "refusal_reasons": ["403 ship not granted to account"],
        "timeout_or_stale_behavior": "Retains last confirmed ship badge with Stale indicator until snapshot arrives.",
        "disabled_condition": "Single option when account only has access to one vessel.",
        "classification": "copy_only",
        "target_ste300": "Ship selector (plain vessel names; no raw hesper_01 in Simple view)",
    },
    {
        "string_key": "ui.mode_toggle",
        "journey": "shared_bridge",
        "web_id": "puUiSimpleBtn",
        "current_text": "SIMPLE",
        "godot_equivalent": "Simple / Advanced toggle",
        "visible_role": "ALL",
        "endpoint_or_command": "Client presentation preference (localStorage)",
        "real_effect": "Toggles between Simple operational layout (default) and Advanced telemetry/diagnostic controls.",
        "success_evidence": "Body class updates immediately; advanced engineering/diagnostic drawers show or hide cleanly.",
        "refusal_reasons": [],
        "timeout_or_stale_behavior": "Local-only; preserved across reconnect.",
        "disabled_condition": "Never disabled.",
        "classification": "copy_only",
        "target_ste300": "Simple view / Advanced view",
    },
    {
        "string_key": "flight.helm.claim",
        "journey": "shared_bridge",
        "web_id": "puClaimHelmBtn",
        "current_text": "CLAIM HELM SEAT",
        "godot_equivalent": "Claim Helm / PuMobileClaimBtn",
        "visible_role": "CAPTAIN, CREW (HELM)",
        "endpoint_or_command": "POST /api/v2/ships/{id}/commands {type: 'claim', seat: 'helm'}",
        "real_effect": "Claims authoritative manual Helm seat for the current session.",
        "success_evidence": "Server snapshot reports seats.helm held by current session; Arm and manual controls unlock.",
        "refusal_reasons": ["403 OBSERVER role cannot claim Helm", "409 seat currently held without takeover"],
        "timeout_or_stale_behavior": "Shows Claim pending until snapshot or HTTP response confirms seat holder.",
        "disabled_condition": "Disabled for OBSERVER with adjacent reason: View only · Only authorized crew can claim Helm.",
        "classification": "copy_only",
        "target_ste300": "Claim Helm",
    },
    {
        "string_key": "flight.helm.release",
        "journey": "shared_bridge",
        "web_id": "puReleaseHelmBtn",
        "current_text": "RELEASE HELM",
        "godot_equivalent": "Release Helm / PuMobileReleaseBtn",
        "visible_role": "HELM_HOLDER",
        "endpoint_or_command": "POST /api/v2/ships/{id}/commands {type: 'release', seat: 'helm'}",
        "real_effect": "Disarms manual drive input and releases the Helm seat cleanly.",
        "success_evidence": "Server snapshot clears helm seat holder and sets drive armed = false.",
        "refusal_reasons": ["403 not holding Helm"],
        "timeout_or_stale_behavior": "Waits for server snapshot confirmation before clearing badge.",
        "disabled_condition": "Disabled when current session does not hold Helm.",
        "classification": "copy_only",
        "target_ste300": "Release Helm",
    },
    {
        "string_key": "flight.helm.arm",
        "journey": "shared_bridge",
        "web_id": "puArmHelmBtn",
        "current_text": "ARM",
        "godot_equivalent": "Arm / PuMobileArmBtn",
        "visible_role": "HELM_HOLDER",
        "endpoint_or_command": "POST /api/v2/ships/{id}/commands {type: 'arm', armed: true|false}",
        "real_effect": "Arms or disarms manual drive execution while holding Helm.",
        "success_evidence": "Server snapshot reflects drive armed state; drive cut lock clears only after controls return to neutral.",
        "refusal_reasons": ["403 Helm not held", "409 drive cut lock requires neutral controls first"],
        "timeout_or_stale_behavior": "Pending state until telemetry confirms armed flag.",
        "disabled_condition": "Disabled if Helm not held or OBSERVER.",
        "classification": "copy_only",
        "target_ste300": "Arm drive / Disarm drive",
    },
    {
        "string_key": "flight.cut_thrust",
        "journey": "shared_bridge",
        "web_id": "puBridgeCutBtn",
        "current_text": "HARD CUT",
        "godot_equivalent": "HARD CUT / PuMobileHardCutBtn / [Space]",
        "visible_role": "CAPTAIN, CREW (HELM)",
        "endpoint_or_command": "POST /api/v2/ships/{id}/commands {type: 'cut'}",
        "real_effect": "Immediately cuts main thrust to 0 N, disarms Helm, and engages drive cut lock (ship coasts on current orbit).",
        "success_evidence": "Server snapshot confirms thrust = 0 N, armed = false, drive cut latch engaged.",
        "refusal_reasons": ["403 OBSERVER cannot cut ship thrust"],
        "timeout_or_stale_behavior": "Fires immediately with zero confirmation dialog; if reply lost, re-reads snapshot thrust.",
        "disabled_condition": "Disabled only for OBSERVER; spatially separated from routine throttle controls.",
        "classification": "copy_only",
        "target_ste300": "Cut thrust (status: Drive cut locked · Return controls to neutral. Re-arm Helm.)",
    },
    {
        "string_key": "nav.route.calculate",
        "journey": "ceres_freight_and_pax",
        "web_id": "puPlanBtn",
        "current_text": "COMPUTE TRANSFER PLANS",
        "godot_equivalent": "Compute Plans / Orbital Calc",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/ships/{id}/plans {destination_id, ...}",
        "real_effect": "Computes real Lambert/Brachistochrone transfer candidates (Conservative, Balanced, Fast) against actual fuel and mass.",
        "success_evidence": "Server returns candidate_hash list with [EST.] burn time, travel time, and propellant mass.",
        "refusal_reasons": ["400 invalid destination", "409 insufficient propellant or ship state ineligible"],
        "timeout_or_stale_behavior": "Shows Calculating route...; on timeout clears pending and allows retry.",
        "disabled_condition": "Disabled when no destination selected or OBSERVER.",
        "classification": "copy_only",
        "target_ste300": "Calculate route / Recalculate route",
    },
    {
        "string_key": "nav.plan.approve",
        "journey": "ceres_freight_and_pax",
        "web_id": "puApproveBtn",
        "current_text": "APPROVE AUTONOMOUS PLAN",
        "godot_equivalent": "Approve Plan / Orbital Approve",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/plans/{id}/approve {candidate_hash, allow_offline_execution: true, supersede_existing: true}",
        "real_effect": "Approves selected route candidate, replaces any active plan, and authorizes offline execution after disconnect.",
        "success_evidence": "HTTP 200 confirms plan state APPROVED; Underway appears only once telemetry shows active burn/transit.",
        "refusal_reasons": ["403 OBSERVER", "409 stale candidate_hash or insufficient fuel"],
        "timeout_or_stale_behavior": "Never claims 'ship departing' on HTTP 200; on lost reply shows Approval status unknown. Check flight plan.",
        "disabled_condition": "Disabled until a calculated candidate is selected or when OBSERVER.",
        "classification": "behavior_unclear",
        "target_ste300": "Approve flight plan + explicit replacement & offline continuation disclosure",
    },
    {
        "string_key": "nav.plan.hold",
        "journey": "ceres_freight_and_pax",
        "web_id": "puHoldBtn",
        "current_text": "HOLD",
        "godot_equivalent": "Hold Plan",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/plans/{id}/actions {action: 'hold'}",
        "real_effect": "Pauses active flight plan into HOLDING state and zeros autopilot thrust.",
        "success_evidence": "Server confirms plan status = HOLDING.",
        "refusal_reasons": ["403 OBSERVER", "409 no active plan"],
        "timeout_or_stale_behavior": "Waits for confirmed plan status before changing badge.",
        "disabled_condition": "Disabled when no active flight plan exists.",
        "classification": "copy_only",
        "target_ste300": "Pause flight plan",
    },
    {
        "string_key": "nav.plan.cut_ambiguity",
        "journey": "ceres_freight_and_pax",
        "web_id": "puCutBtn",
        "current_text": "HARD CUT / TAKE HELM",
        "godot_equivalent": "Plan Cut",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/plans/{id}/actions {action: 'cut'} -> autonomy.hard_cut()",
        "real_effect": "Cuts plan thrust and sets plan to HOLDING (identical to hold); DOES NOT claim Helm seat!",
        "success_evidence": "Server sets plan status = HOLDING; Helm seat remains unchanged.",
        "refusal_reasons": ["403 OBSERVER", "409 no active plan"],
        "timeout_or_stale_behavior": "Misleading current label promises Helm takeover; approved A10 decision separates Cut thrust, Pause flight plan, Abort flight plan, and Claim Helm.",
        "disabled_condition": "Disabled when no active plan exists.",
        "classification": "behavior_unclear",
        "target_ste300": "Consolidate/replace with distinct Pause flight plan + Cut thrust + Claim Helm",
    },
    {
        "string_key": "nav.plan.abort",
        "journey": "ceres_freight_and_pax",
        "web_id": "puAbortBtn",
        "current_text": "ABORT",
        "godot_equivalent": "Abort Plan",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/plans/{id}/actions {action: 'abort'}",
        "real_effect": "Permanently terminates the active flight plan (ABORTED); ship coasts on current orbit.",
        "success_evidence": "Server confirms plan status = ABORTED.",
        "refusal_reasons": ["403 OBSERVER", "409 no active plan"],
        "timeout_or_stale_behavior": "Requires explicit confirmation dialog ('Abort flight plan?' / 'Abort flight plan' / 'Keep flight plan').",
        "disabled_condition": "Disabled when no active plan exists.",
        "classification": "copy_only",
        "target_ste300": "Abort flight plan",
    },
    {
        "string_key": "commerce.freight.lifecycle",
        "journey": "hesper_water_ice_freight",
        "web_id": "puContractsList",
        "current_text": "ACCEPT / LOAD 450 KG CARGO / DELIVER",
        "godot_equivalent": "Trade tab Accept / Load / Deliver",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/contracts/{id}/accept; POST /api/v2/ships/{id}/trade (load_contract / deliver_contract)",
        "real_effect": "Reserves contract, loads physical cargo into hold at origin berth, delivers at destination berth for exact-once payout receipt.",
        "success_evidence": "Cargo hold mass updates on load; payout confirmed ONLY when server posts settlement receipt ('2,200 Cr received').",
        "refusal_reasons": ["403 OBSERVER", "409 not docked at origin/destination or hold full"],
        "timeout_or_stale_behavior": "On lost HTTP reply after dispatch: 'Result unknown. Check receipts.' — zero automatic double-retry.",
        "disabled_condition": "Load/Deliver disabled when undocked or at wrong berth, showing exact station required.",
        "classification": "copy_only",
        "target_ste300": "Accept contract -> Load cargo -> Docked · Deliver cargo -> Cargo delivered · 2,200 Cr received",
    },
    {
        "string_key": "passengers.watch_brief",
        "journey": "meridian_passenger_watch",
        "web_id": "puWatchServe",
        "current_text": "Serve the meal / Keep stores / Quiet mode: Off / Dismiss brief",
        "godot_equivalent": "Watch Officer Brief panel / Mobile Watch card",
        "visible_role": "CAPTAIN (decision), CREW/OBSERVER (view)",
        "endpoint_or_command": "POST /api/v2/ships/{id}/passengers/action (accept/board/disembark/watch_brief)",
        "real_effect": "Boards/disembarks named passengers, or resolves captain-authorized meal decision consuming real provisions and reducing fatigue.",
        "success_evidence": "Passenger manifest count, provisions mass, fatigue, and settlement receipt update monotonically; zero offline auto-spend.",
        "refusal_reasons": ["403 Only the captain can answer", "409 insufficient provisions or expired at hard latch"],
        "timeout_or_stale_behavior": "Pending choice expires safely at destination hard latch and appears in Return Brief.",
        "disabled_condition": "Decision controls disabled for CREW/OBSERVER with reason 'Only the captain can answer.'",
        "classification": "copy_only",
        "target_ste300": "Serve meal / Keep stores / Quiet mode / Dismiss brief / Disembark passengers",
    },
    {
        "string_key": "service.refuel_and_repair",
        "journey": "hesper_and_meridian_dock_service",
        "web_id": "puRefuelBtn",
        "current_text": "REFUEL MAIN (+150 kg) / FILL TANK (FULL) / REPAIR HULL & SYS",
        "godot_equivalent": "Service tab Refuel / Repair / Provisions",
        "visible_role": "CAPTAIN, CREW",
        "endpoint_or_command": "POST /api/v2/ships/{id}/service (refuel_main / repair_hull / resupply_provisions)",
        "real_effect": "Consumes real station stock and credits to replenish ship propellant, hull integrity, or crew provisions while docked.",
        "success_evidence": "Tank kg / hull integrity / credit balance update via confirmed service receipt; blocked if port has a shortage.",
        "refusal_reasons": ["403 OBSERVER", "409 not docked, tank full, insufficient credits, or station service halted by shortage"],
        "timeout_or_stale_behavior": "Never auto-authorized offline; pre-booked berth service requires explicit captain confirmation after docking.",
        "disabled_condition": "Disabled when undocked, tank full, or port service unavailable, showing exact reason.",
        "classification": "copy_only",
        "target_ste300": "Refuel main / Fill main tank / Repair hull / Resupply provisions",
    },
    {
        "string_key": "shipos.backup_command",
        "journey": "shared_shipos_backup",
        "web_id": "puShipOsSubmitBtn",
        "current_text": "RUN",
        "godot_equivalent": "ShipOS Panel Execute / web /term",
        "visible_role": "ALL (read), CAPTAIN/CREW (exec)",
        "endpoint_or_command": "POST /api/v2/ships/{id}/shipos",
        "real_effect": "Executes backup ShipOS text commands through the exact same permission and simulation rules as GUI controls.",
        "success_evidence": "Structured command output lines returned from flight_lab/universe/pu_shipos.py.",
        "refusal_reasons": ["403 seat/role denied", "400 unknown command or usage error"],
        "timeout_or_stale_behavior": "Displays command timeout without mutating local truth.",
        "disabled_condition": "Empty input ignored.",
        "classification": "copy_only",
        "target_ste300": "Run command (preserve all existing CLI command syntax)",
    },
]

PROTOTYPE_CONFLICTS: list[dict[str, str]] = [
    {
        "id": "CONFLICT-01",
        "topic": "Tech stack boundary",
        "prototype_or_source": "spaceship-ui.zip uses React 19 + Tailwind v4 + Vite 8 + localStorage + 1 Hz setInterval",
        "live_repo_reality": "web_cockpit/ is zero-build vanilla ESM + CSS (safe_dom.js, zero node_modules per AGENTS.md)",
        "resolution": "Adopt Stitch/AI Studio layout geometry in zero-build shipos_tokens.css + shipos_components.js; discard React/Tailwind/Vite and all mock state.",
    },
    {
        "id": "CONFLICT-02",
        "topic": "Controlled language standard",
        "prototype_or_source": "AI Studio prototype used ALL-CAPS ASD-STE100 ('START AUTOPILOT PLAN', '132.4 KM/S', 'HESPER_01')",
        "live_repo_reality": "ShipOS-STE-300 v1.0.0 check.py requires sentence case, SI unit casing with NBSP, no raw IDs in Simple view, evidence-bound outcomes",
        "resolution": "ShipOS-STE-300 v1.0.0 is normative across Web, Godot, Android, ShipOS, and Tutorials.",
    },
    {
        "id": "CONFLICT-03",
        "topic": "Visual & accessibility spec",
        "prototype_or_source": "Stitch uses 13 px body, 12 px labels, 1 px focus, animate-subtle-pulse/radar-ping, external CDN fonts",
        "live_repo_reality": "STE-300 Section 8 mandates 16 px body, 14 px secondary, 28-36 px metrics, >9:1 palette, 3 px focus, >=48x48 touch, zero glow/scanlines/pulse, offline fonts",
        "resolution": "Hybrid Graphite-Obsidian canvas (#0B0F14 / #172531) with STE-300 contrast-verified palette, bundled offline IBM Plex Sans + Noto Sans Mono, 3 px focus, >=48x48 touch.",
    },
    {
        "id": "CONFLICT-04",
        "topic": "Plan cut vs Helm takeover (#puCutBtn)",
        "prototype_or_source": "Live web #puCutBtn says 'HARD CUT / TAKE HELM'",
        "live_repo_reality": "universe.js:7470 sends plan action 'cut' -> autonomy.hard_cut() -> HOLDING (does NOT claim Helm seat!)",
        "resolution": "Replace misleading button with separate Cut thrust, Pause flight plan, Abort flight plan (confirmed), and Claim Helm.",
    },
    {
        "id": "CONFLICT-05",
        "topic": "Premature departure & payment claims",
        "prototype_or_source": "Prototype adds rewardCr on accept; live universe.js:7455 prints 'ship departing & executing offline!' on HTTP 200",
        "live_repo_reality": "Approval != departure; contract accept != settled payout receipt",
        "resolution": "Strict evidence-bound copy: Flight plan approved / Contract accepted; show Underway or Cr received only on confirmed server telemetry/receipt.",
    },
    {
        "id": "CONFLICT-06",
        "topic": "Non-existent prototype features vs real PU depth",
        "prototype_or_source": "Prototype invents Bay B repair drone, per-room kPa bulkhead doors, STOP REACTOR, POST /api/bridge/sync, RESET CONSOLE; omits multi-ship, passengers, Company/Fleet, Mining, Science, Racing, Authored Journeys, ShipOS",
        "live_repo_reality": "Python PU has real subsystem/deck wear, engineering cooling/radiators/breakers, Bearer/invite auth, and full Living Sol civilian loops",
        "resolution": "Never invent fake capabilities; wire Damage/Engineering schematic to real subsystems/maintenance and keep all live PU systems first-class.",
    },
    {
        "id": "CONFLICT-07",
        "topic": "Franchise display names",
        "prototype_or_source": "Repo has display hits for Tycho (105), Epstein (52), Juice (38), Rocinante (5), MCRN (4), UNN (1), Belter (1)",
        "live_repo_reality": "Persistent IDs/save keys (epstein_torch, tycho_union, rocinante, stim_load) must remain immutable",
        "resolution": "Display-only migration to original names (Longburn drive, Acceleration aid, Wick Yard / Belt Yard Union, Coalition Navy, Belt veteran, UCS Meridian) while preserving every wire/save ID.",
    },
]


class _HtmlControlParser(HTMLParser):
    INTERACTIVE_TAGS = {"button", "select", "input", "textarea", "a"}

    def __init__(self, rel_path: str) -> None:
        super().__init__(convert_charrefs=True)
        self.rel_path = rel_path
        self.controls: list[dict[str, Any]] = []
        self._current: dict[str, Any] | None = None
        self._depth = 0
        self._text_parts: list[str] = []
        self._container_stack: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in ("form", "dialog"):
            self._container_stack.append((t, attr_map.get("id", "")))
        if self._current is not None:
            self._depth += 1
            return
        if t in self.INTERACTIVE_TAGS:
            # Skip non-interactive anchors without href/id/onclick/role=button
            if t == "a" and not (attr_map.get("id") or attr_map.get("href") or attr_map.get("role") == "button"):
                return
            line, _ = self.getpos()
            data_attrs = {k: v for k, v in attr_map.items() if k.startswith("data-")}
            container_id = ""
            for _, cid in reversed(self._container_stack):
                if cid:
                    container_id = cid
                    break
            entry = {
                "tag": t,
                "id": attr_map.get("id", ""),
                "type": attr_map.get("type", ""),
                "data_attrs": data_attrs,
                "container_id": container_id,
                "href": attr_map.get("href", "") if t == "a" else "",
                "aria_label": attr_map.get("aria-label", ""),
                "title": attr_map.get("title", ""),
                "file": self.rel_path,
                "line": line,
                "text": "",
            }
            if t == "input":
                entry["text"] = attr_map.get("placeholder", "") or attr_map.get("value", "")
                self.controls.append(entry)
            else:
                self._current = entry
                self._depth = 1
                self._text_parts = []

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("form", "dialog") and self._container_stack:
            for idx in range(len(self._container_stack) - 1, -1, -1):
                if self._container_stack[idx][0] == t:
                    self._container_stack.pop(idx)
                    break
        if self._current is None:
            return
        self._depth -= 1
        if self._depth <= 0 or t == self._current["tag"]:
            text = " ".join(" ".join(self._text_parts).split())
            self._current["text"] = text[:120]
            self.controls.append(self._current)
            self._current = None
            self._depth = 0
            self._text_parts = []


def _index_js_references() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Map DOM IDs and data-* attribute selectors in web_cockpit/js/**/*.js to file:line hits."""
    js_root = ROOT / "web_cockpit" / "js"
    id_refs: dict[str, list[str]] = {}
    data_refs: dict[str, list[str]] = {}
    id_re = re.compile(r"""['"#]([A-Za-z][A-Za-z0-9_-]{2,})['"]""")
    data_re = re.compile(r"""(data-[a-z0-9-]+)""")
    for path in sorted(js_root.rglob("*.js")):
        rel = path.relative_to(ROOT).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for match in id_re.finditer(line):
                tok = match.group(1)
                bucket = id_refs.setdefault(tok, [])
                if len(bucket) < 6:
                    bucket.append(f"{rel}:{lineno}")
            for match in data_re.finditer(line):
                dat = match.group(1)
                bucket = data_refs.setdefault(dat, [])
                if len(bucket) < 6:
                    bucket.append(f"{rel}:{lineno}")
    return id_refs, data_refs


def scan_web_surfaces() -> list[dict[str, Any]]:
    js_refs, data_refs = _index_js_references()
    results: list[dict[str, Any]] = []
    for rel in WEB_PAGES:
        path = ROOT / rel
        if not path.is_file():
            continue
        parser = _HtmlControlParser(rel)
        parser.feed(path.read_text(encoding="utf-8", errors="replace"))
        controls = parser.controls
        mapped_count = 0
        for ctrl in controls:
            cid = ctrl["id"]
            refs: list[str] = []
            if cid and cid in js_refs:
                refs.extend(js_refs[cid])
            if not refs and ctrl["data_attrs"]:
                for dat in ctrl["data_attrs"]:
                    if dat in data_refs:
                        refs.extend(f"{dat}@{r}" for r in data_refs[dat][:3])
            if not refs and ctrl["type"] == "submit" and ctrl["container_id"] in js_refs:
                refs.extend(f"submit:{ctrl['container_id']}@{r}" for r in js_refs[ctrl["container_id"]][:3])
            if not refs and ctrl["tag"] == "a" and ctrl["href"]:
                refs.append(f"href:{ctrl['href']}")
            ctrl["js_refs"] = refs
            if refs:
                mapped_count += 1
        id_controls = [c for c in controls if c["id"]]
        results.append({
            "surface": rel,
            "kind": "web_page",
            "control_count": len(controls),
            "id_control_count": len(id_controls),
            "mapped_control_count": mapped_count,
            "controls": controls,
        })
    return results


def scan_godot_panel(rel: str, kind: str) -> dict[str, Any]:
    path = ROOT / rel
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    controls: list[dict[str, Any]] = []

    # Patterns covering Godot UI button/input/tab definitions & signal connections
    decl_re = re.compile(r"""^\s*(?:var|@onready\s+var)\s+([A-Za-z0-9_]+)\s*:\s*(Button|OptionButton|CheckButton|CheckBox|LineEdit|TabBar|TabContainer|MenuButton|SpinBox|HSlider|VSlider)\b""")
    btn_new_re = re.compile(r"""^\s*(?:var\s+)?([A-Za-z0-9_]+)\s*:?=\s*(Button|OptionButton|CheckButton|CheckBox|LineEdit|TabBar|MenuButton)\.new\(\)""")
    helper_btn_re = re.compile(r"""(?:_make_btn|_add_btn|_mk_btn|_make_action_btn|_add_mobile_btn|_make_nav_btn|_create_btn)\s*\(\s*["']([^"']+)["']""")
    text_assign_re = re.compile(r"""^\s*([A-Za-z0-9_]+)\.text\s*=\s*["']([^"']+)["']""")
    connect_re = re.compile(r"""([A-Za-z0-9_]+)\.(pressed|toggled|item_selected|text_submitted|tab_changed|value_changed)\.connect\(([^)]+)\)""")

    text_by_var: dict[str, str] = {}
    handler_by_var: dict[str, list[str]] = {}
    seen_vars: dict[str, dict[str, Any]] = {}

    for lineno, line in enumerate(lines, 1):
        tm = text_assign_re.search(line)
        if tm:
            text_by_var[tm.group(1)] = tm.group(2)
        cm = connect_re.search(line)
        if cm:
            var_name, sig, target = cm.group(1), cm.group(2), cm.group(3).strip()
            handler_by_var.setdefault(var_name, []).append(f"{sig}->{target}@{lineno}")

    for lineno, line in enumerate(lines, 1):
        dm = decl_re.search(line) or btn_new_re.search(line)
        if dm:
            var_name, cls = dm.group(1), dm.group(2)
            if var_name not in seen_vars:
                entry = {
                    "var": var_name,
                    "widget": cls,
                    "text": text_by_var.get(var_name, ""),
                    "file": rel,
                    "line": lineno,
                    "handlers": handler_by_var.get(var_name, []),
                }
                seen_vars[var_name] = entry
                controls.append(entry)
        hm = helper_btn_re.search(line)
        if hm:
            controls.append({
                "var": f"helper_btn_{lineno}",
                "widget": "Button",
                "text": hm.group(1),
                "file": rel,
                "line": lineno,
                "handlers": [f"helper@{lineno}"],
            })

    # Also capture any connected button vars not explicitly typed above
    for var_name, handlers in handler_by_var.items():
        if var_name not in seen_vars:
            line_num = int(handlers[0].rsplit("@", 1)[1])
            controls.append({
                "var": var_name,
                "widget": "SignalControl",
                "text": text_by_var.get(var_name, ""),
                "file": rel,
                "line": line_num,
                "handlers": handlers,
            })

    controls.sort(key=lambda c: (c["line"], c["var"]))
    return {
        "surface": rel,
        "kind": kind,
        "line_count": len(lines),
        "control_count": len(controls),
        "mapped_control_count": sum(1 for c in controls if c["handlers"]),
        "controls": controls,
    }


def scan_shipos_commands() -> dict[str, Any]:
    pu_path = ROOT / "flight_lab" / "universe" / "pu_shipos.py"
    pu_src = pu_path.read_text(encoding="utf-8", errors="replace")
    pu_cmds: set[str] = set()
    for m in re.finditer(r"""\bif\s+cmd\s*==\s*["']([a-z0-9_-]+)["']""", pu_src):
        pu_cmds.add(m.group(1))
    for m in re.finditer(r"""\bif\s+cmd\s+in\s*\(([^)]+)\)""", pu_src):
        for tok in re.findall(r"""["']([a-z0-9_-]+)["']""", m.group(1)):
            pu_cmds.add(tok)
    for m in re.finditer(r"""\belif\s+cmd\s*==\s*["']([a-z0-9_-]+)["']""", pu_src):
        pu_cmds.add(m.group(1))
    for m in re.finditer(r"""\belif\s+cmd\s+in\s*\(([^)]+)\)""", pu_src):
        for tok in re.findall(r"""["']([a-z0-9_-]+)["']""", m.group(1)):
            pu_cmds.add(tok)

    local_path = ROOT / "flight_lab" / "shipos.py"
    local_src = local_path.read_text(encoding="utf-8", errors="replace")
    local_cmds = sorted(set(re.findall(r"""["']([a-z][a-z0-9_ -]{1,20})["']\s*:""", local_src)))[:60]

    return {
        "pu_shipos_file": "flight_lab/universe/pu_shipos.py",
        "pu_command_count": len(pu_cmds),
        "pu_commands": sorted(pu_cmds),
        "local_shipos_file": "flight_lab/shipos.py",
        "local_token_samples": local_cmds,
    }


def scan_tutorials_and_stories() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for kind, rel in TUTORIAL_AND_STORY_SURFACES:
        path = ROOT / rel
        if not path.is_file():
            continue
        info: dict[str, Any] = {
            "kind": kind,
            "file": rel,
            "bytes": path.stat().st_size,
        }
        if rel.endswith(".json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                info["id"] = data.get("id") or data.get("version") or path.stem
                if "lessons" in data and isinstance(data["lessons"], list):
                    info["lesson_count"] = len(data["lessons"])
                if "templates" in data and isinstance(data["templates"], list):
                    info["template_count"] = len(data["templates"])
            elif isinstance(data, list):
                info["entry_count"] = len(data)
        else:
            info["line_count"] = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        items.append(info)
    return items


def build_inventory() -> dict[str, Any]:
    web = scan_web_surfaces()
    godot_desktop = [scan_godot_panel(rel, "godot_desktop") for rel in GODOT_DESKTOP_PANELS if (ROOT / rel).is_file()]
    godot_mobile = [scan_godot_panel(rel, "godot_mobile") for rel in GODOT_MOBILE_PANELS if (ROOT / rel).is_file()]
    shipos = scan_shipos_commands()
    tutorials = scan_tutorials_and_stories()

    universe_surface = next((s for s in web if s["surface"] == "web_cockpit/universe.html"), None)
    universe_ids = {c["id"] for c in (universe_surface["controls"] if universe_surface else []) if c["id"]}
    missing_pilot_ids = [
        row["web_id"] for row in CERES_PILOT_MATRIX
        if row["web_id"] and row["web_id"] not in universe_ids and row["web_id"] != "puContractsList"
    ]

    summary = {
        "web_pages_count": len(web),
        "web_total_controls": sum(s["control_count"] for s in web),
        "universe_html_controls": universe_surface["control_count"] if universe_surface else 0,
        "universe_html_id_controls": universe_surface["id_control_count"] if universe_surface else 0,
        "universe_html_mapped_controls": universe_surface["mapped_control_count"] if universe_surface else 0,
        "godot_desktop_panels_count": len(godot_desktop),
        "godot_desktop_total_controls": sum(s["control_count"] for s in godot_desktop),
        "godot_mobile_panels_count": len(godot_mobile),
        "godot_mobile_total_controls": sum(s["control_count"] for s in godot_mobile),
        "shipos_pu_command_count": shipos["pu_command_count"],
        "tutorial_and_story_files_count": len(tutorials),
        "ceres_pilot_entries_count": len(CERES_PILOT_MATRIX),
        "prototype_conflicts_count": len(PROTOTYPE_CONFLICTS),
        "missing_pilot_ids": missing_pilot_ids,
    }

    return {
        "schema_version": "a10.inventory.v1",
        "baseline_commit": "14aa6e2",
        "summary": summary,
        "web_surfaces": web,
        "godot_desktop_surfaces": godot_desktop,
        "godot_mobile_surfaces": godot_mobile,
        "shipos_commands": shipos,
        "tutorials_and_stories": tutorials,
        "ceres_pilot_matrix": CERES_PILOT_MATRIX,
        "prototype_conflicts": PROTOTYPE_CONFLICTS,
    }


def verify_inventory(inventory_path: Path = INVENTORY_PATH) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not inventory_path.is_file():
        return False, [f"Inventory file missing: {inventory_path}"]

    recorded = json.loads(inventory_path.read_text(encoding="utf-8"))
    live = build_inventory()

    if live["summary"]["missing_pilot_ids"]:
        errors.append(f"Ceres pilot matrix references missing universe.html IDs: {live['summary']['missing_pilot_ids']}")

    # Verify 100% of live universe.html id controls are accounted for in recorded inventory
    def _universe_id_map(inv: dict[str, Any]) -> dict[str, dict[str, Any]]:
        for s in inv.get("web_surfaces", []):
            if s.get("surface") == "web_cockpit/universe.html":
                return {c["id"]: c for c in s.get("controls", []) if c.get("id")}
        return {}

    rec_u = _universe_id_map(recorded)
    live_u = _universe_id_map(live)
    missing_u = sorted(set(live_u) - set(rec_u))
    extra_u = sorted(set(rec_u) - set(live_u))
    if missing_u:
        errors.append(f"universe.html IDs missing from surface_inventory.json ({len(missing_u)}): {missing_u[:10]}")
    if extra_u:
        errors.append(f"Stale universe.html IDs in surface_inventory.json ({len(extra_u)}): {extra_u[:10]}")

    # Verify unmapped universe.html buttons
    unmapped_u_btns = [
        cid for cid, ctrl in live_u.items()
        if ctrl["tag"] == "button" and not ctrl.get("js_refs")
    ]
    if unmapped_u_btns:
        errors.append(f"universe.html buttons without JS handler reference ({len(unmapped_u_btns)}): {unmapped_u_btns[:10]}")

    # Verify Godot PU panel controls (orbital_transfer_panel.gd + mobile_pu_hud.gd)
    def _godot_var_set(inv: dict[str, Any], surface_path: str) -> set[str]:
        for bucket in ("godot_desktop_surfaces", "godot_mobile_surfaces"):
            for s in inv.get(bucket, []):
                if s.get("surface") == surface_path:
                    return {f"{c['var']}:{c['widget']}" for c in s.get("controls", [])}
        return set()

    for panel in ("cockpit/orbital_transfer_panel.gd", "cockpit/mobile_pu_hud.gd"):
        rec_g = _godot_var_set(recorded, panel)
        live_g = _godot_var_set(live, panel)
        if not live_g:
            errors.append(f"No Godot controls extracted for {panel}")
        missing_g = sorted(live_g - rec_g)
        if missing_g:
            errors.append(f"{panel} controls missing from inventory ({len(missing_g)}): {missing_g[:10]}")

    # Verify all 10 web pages, 17 desktop panels, 2 mobile panels are present
    if len(recorded.get("web_surfaces", [])) < len(WEB_PAGES):
        errors.append(f"Expected {len(WEB_PAGES)} web surfaces, found {len(recorded.get('web_surfaces', []))}")
    if len(recorded.get("godot_desktop_surfaces", [])) < len(GODOT_DESKTOP_PANELS):
        errors.append(f"Expected {len(GODOT_DESKTOP_PANELS)} Godot desktop panels, found {len(recorded.get('godot_desktop_surfaces', []))}")
    if len(recorded.get("godot_mobile_surfaces", [])) < len(GODOT_MOBILE_PANELS):
        errors.append(f"Expected {len(GODOT_MOBILE_PANELS)} Godot mobile panels, found {len(recorded.get('godot_mobile_surfaces', []))}")

    # Verify ShipOS commands and Ceres pilot entries
    if recorded.get("shipos_commands", {}).get("pu_command_count", 0) < 35:
        errors.append("Expected >= 35 PU ShipOS commands in inventory")
    if len(recorded.get("ceres_pilot_matrix", [])) < 15:
        errors.append("Expected >= 15 Ceres pilot handler entries")

    return (len(errors) == 0), errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A10.0 surface inventory generator & verifier")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--generate", action="store_true", help="Write docs/persistent/a10_inventory/surface_inventory.json")
    group.add_argument("--verify", action="store_true", help="Verify surface_inventory.json matches live repository")
    args = parser.parse_args(argv)

    if args.generate:
        inv = build_inventory()
        INVENTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        INVENTORY_PATH.write_text(json.dumps(inv, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        s = inv["summary"]
        print(
            f"Generated {INVENTORY_PATH.relative_to(ROOT)}: "
            f"web={s['web_pages_count']} pages ({s['web_total_controls']} controls; "
            f"universe.html={s['universe_html_id_controls']} IDs, {s['universe_html_mapped_controls']} mapped), "
            f"godot_desktop={s['godot_desktop_panels_count']} panels ({s['godot_desktop_total_controls']} controls), "
            f"godot_mobile={s['godot_mobile_panels_count']} panels ({s['godot_mobile_total_controls']} controls), "
            f"shipos_pu={s['shipos_pu_command_count']} commands, "
            f"ceres_pilot={s['ceres_pilot_entries_count']} entries."
        )
        return 0

    ok, errors = verify_inventory()
    if ok:
        inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
        s = inv["summary"]
        print(
            f"A10_INVENTORY_OK: {s['web_pages_count']} web pages, "
            f"{s['universe_html_id_controls']} universe.html IDs, "
            f"{s['godot_desktop_panels_count']} Godot desktop panels, "
            f"{s['godot_mobile_panels_count']} Godot mobile panels, "
            f"{s['shipos_pu_command_count']} PU ShipOS commands, "
            f"{s['ceres_pilot_entries_count']} Ceres pilot rows verified."
        )
        return 0
    for err in errors:
        print(f"A10_INVENTORY_FAIL: {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
