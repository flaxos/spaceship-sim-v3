# Android flight-client parity — A6M

**Status:** M0 and M1 candidate based on `ecae1a5` (PR #171). The [A6M evidence ledger](../../TEST_EVIDENCE.md#android-touch-flight-a6m) tracks implementation and verification. Full civilian page and action parity and physical handset acceptance are open.

## Player promise

A captain can start a trip on Chrome, put the phone in their pocket, return via Android, plan the next voyage, and actually fly and dock the same ship using touch. Android is a full civilian flight client, with a phone-appropriate information architecture and the same authoritative PU state, permissions and player outcomes as web. Preserve desktop/HOTAS and existing saved worlds.

## Why previous acceptance did not catch this

Flax reports the Orbital page still does not work on his handset, despite #134+ adding tabs and passing host-side checks. `cockpit/tests/test_g03_mobile_pu_companion_ui.gd` directly emits tab `pressed` signals and overrides viewport/safe area; `test_phase6_android_parity_ui.gd` also invokes page/buttons programmatically. These prove UI wiring but cannot prove that a physical Android pointer reaches the actual button or that the exported build is the one installed. `mobile_pu_hud.gd` currently labels itself a companion HUD; its drag/pinch gestures manipulate the camera rather than the ship, and its thumb cluster favours discrete assists. Desktop `helm.gd` already refreshes manual demands using `pu_client.gd`; retain the existing simulated civilian navigation contract and server authority. Do not guess whether the Orbital problem is a stale APK, input routing, safe area, hidden parent, overlay, scaling, or live data error; reproduce first.

## M0 — Reproduce and fix real handset navigation

- Record exact installed version/build ID, APK certificate and SHA-256 of candidate; Android OS, screen size/insets, orientation, accessibility scale, renderer and actual server endpoint. Check normal app launch/rejoin rather than test-only startup flags. Include an obvious build marker on Connect and the cockpit for UAT.
- Follow actual pointer input: Cockpit → Orbital → station selection → route details → plan/confirm → Voyager → Cockpit and Android Back. Verify every other visible tab opens, scrolls, responds and returns. Capture screenshots or short recording at each transition; identify and fix the obstructing input/layout/state condition rather than merely adding another button.
- Use a responsive bottom nav or expandable page selector with persistent Cockpit and Orbital entry points; a comfortably sized scrollable/deck selector must expose all other pages. Minimum 44 logical px hit targets, readable text, notch/system-bar and keyboard-safe layout, real gesture input, no overlapping panels; portrait can have a clearly documented supported fallback if landscape is required for the 3D bridge.
- Orbital is an actual full-width interactive map of the same server state as Chrome: tap selects a body, ship or station, pan/zoom independently, read route and current journey information, choose eligible destination and open the existing confirmation flow. Show useful loading/empty/stale/error states instead of a blank screen. Render/update per visibility and profile device frame times. Compare map object IDs, state timestamps and selected station details with web.

## M1 — Manual touch Helm, not camera movement

- On Cockpit make flight mode and camera mode explicitly distinct, with flight-control enablement visible. Offer two comfortable configurable thumb regions (orientation and translation), accessible roll/vertical translation and throttle controls, clear current demand and actual movement feedback, neutral/deadzone and sensitivity settings. Arrange controls clear of important HUD information; preserve view gestures away from flight controls. Prototype two layouts and pick by actual play, not visual novelty.
- Use the same existing authority and civilian manual flight pathways as the desktop. Expose claim, arm, release, zero demand/cut, undock and latch with eligible state shown. A finger release, cancellation, backgrounding, focus loss, tab switch, interruption, reconnect or authority loss must clear held input; test conflicting simultaneous gestures and deny unauthorized input. No silent control takeover, no accidental thrust while navigating a menu, no automatic pilot activation on resume. Keep local camera motion separate from observed ship motion.
- Show relative velocity, target range, alignment, approach and docking cues in plain pilot language. Make assisted flight choices and the remaining voyage state accessible, with clear manual/assisted transitions. Preserve server-defined fuel and other constraints.

## M2 — Civilian page and action parity contract

- Inventory current web PU player pages/actions against Android per supported captain/crew role (Orbital/navigation, voyage/Helm, cargo/trade, mining, services/shipyard, career/company/fleet, passengers, crew, communications, events and reconnect). For every row record page, action, authoritative data/permission, entry point, required vs deferred and proof. Touch layout may differ; do not mark a row complete just because a label exists. Admin/Creator desktop-only workflows may remain explicitly separate.
- Common player actions must read and affect the same authoritative world in either client: accept mission, choose destination, inspect manifest and station services, confirm eligible purchase/transfer and delivery, inspect return brief, send permitted civilian crew actions. Check errors, loading and reconnect states; no duplicate requests/payments; preserve web and PC behaviour.

## M3 — Packaged release and actual play

- Build signed ARM64 APK using `tools/export_android_apk.py`, increment versionCode and visible version together, validate existing package/signature compatibility, and verify export contents. Use existing checkout, disposable save and spare output volume if needed; stop heavy build below 4 GiB free. No live-world mutation by tests.
- Automated UI checks must drive real viewport pointer/touch events rather than only `.pressed.emit()`. Cover 844×390, 915×412, and asymmetric inset/keyboard conditions; test all tab routes plus multitouch, lift/cancel, authority and handoff. Run desktop Godot/Chrome regression and live isolated server trace. In a packaged emulator/device, test installed build via normal entry and compare browser snapshots.
- Physical UAT checklist: fresh sign-in or existing token continuity; visible build ID; open and use Orbital; plot one route; claim/arm Helm; undock and manually steer/translate/throttle in a safe civilian area; return controls to neutral; dock; complete a cargo/service action; switch to Chrome and see identical authoritative state; background and reconnect with no unintended movement. Record failed and untested rows separately. Human acceptance stays open until Flax flies on the actual phone. Supply a direct downloadable verified APK, build ID, install-over-existing instructions and short checklist.

**Release gate:** a complete civilian journey through normal touch input on a physical handset, identical server outcomes visible from Chrome, no critical clipping or stuck controls, and no regressions on desktop. If handset evidence is unavailable, merge only appropriately labelled automated changes and leave M3 physical acceptance open. Do not claim parity merely from host-side layout or APK resources.

## Sequencing and economical execution

A6M is a near-term UAT blocker, before A8 release and A9 engine modernization; undertake it at the next safe Spaceship writing slot, after existing dirty work/PR has been reconciled. M0 is the first task and must get a verified actual input path before M1–M3 extend it. Use one fresh bounded Sol Medium build for straightforward UI and input integration; stronger reasoning only if reproduced diagnosis requires it. Follow one-writer checkout, focused regression and PR/merge gates. No heavy build or model launch until the next checked quota window; prepare small scoped handoff from this file, not the entire old conversation.
