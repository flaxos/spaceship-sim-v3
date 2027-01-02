# Living Sol A10 — ShipOS Operational Interface & Language Modernisation

**Programme Status:** Release Candidate Verified (`A10.0–A10.6` complete; Human 2-Second Readability Trial & Physical Android Handset UAT explicitly OPEN — see [LIVING_SOL_A10_RELEASE_EVIDENCE.md](LIVING_SOL_A10_RELEASE_EVIDENCE.md))  
**Scope:** End-to-end operational interface, industrial design system, and `ShipOS-STE-300 v1.0.0` controlled-language modernisation across Web (`web_cockpit/`), Native Godot (`cockpit/`), Android Companion (`cockpit/mobile_pu_hud.gd`), ShipOS Terminal (`flight_lab/universe/pu_shipos.py`), and Tutorials/Campaigns.  
**Authority Contract:** The Python Persistent Universe remains the sole authority for ship kinematics, economy, crew, routes, time, permissions, and settlement receipts. Zero protocol wire keys, persistent entity IDs, SQLite schema versions (`PRAGMA user_version == 4`), Sol `catalogue_hash`, Android signing identity (`49fe466d...`), or physics rules are altered. Zero React/Tailwind/Vite/npm build chains are added to V3.

---

## 1. Approved Architecture & Policy Decisions

Confirmed with Flax prior to A10.0 implementation:

1. **Zero-Build Stack Boundary:** Extract layout geometry and crisp industrial visual discipline from the Stitch `"PU Ceres Tactical"` (`projects/16123933576832079126`) and AI Studio (`spaceship-ui.zip`) prototypes directly into V3's zero-build vanilla ESM + CSS (`web_cockpit/css/shipos_tokens.css`, `web_cockpit/js/shipos_components.js`, `safe_dom.js`) and mirrored Godot theme tokens (`cockpit/theme/shipos_tokens.json`, `expanse_tokens.gd`, `expanse_theme.gd`). Discard React/Tailwind/Vite, mock `setInterval` loops, and `localStorage` simulation caches.
2. **Normative Language Standard (`ShipOS-STE-300 v1.0.0`):** Sentence case (`Approve flight plan`, `Calculate route`, `Cut thrust`, `Connection settings`), SI unit casing with nonbreaking spaces (`450 kg`, `132.4 km/s`, `2 h 05 min`, `2,200 Cr`), zero raw entity IDs in Simple view, strict evidence-bound status claims (approval ≠ departure, contract accept ≠ receipt, docked ≠ arriving ≠ drive cut lock).
3. **Original Lore & Franchise Display Names (Display-Only; IDs Immutable):**
   - Keep all persistent save/wire IDs untouched (`epstein_torch`, `tycho_union`, `rocinante`, `stim_load`).
   - Display replacements: **`Longburn drive`** (for `Epstein Torch`), **`Acceleration aid`** (for `Juice`), **`Wick Yard` / `Belt Yard Union`** (for `Tycho Station` / `Tycho Union` display text), **`UCS Meridian`** / **`Meridian`** (no `Rocinante`), **`Coalition Navy`** / **`Belt veteran`** (no `MCRN`, `UNN`, `Belter`).
   - Keep all 12 `STORY-proposals.json` entries excluded from operational copy (`proposal-only`) in A10.1; adopt selected flavor names in A10.5 after reviewing the generated Excel workbook.
4. **Plan Cut vs Pause Consolidation:** Replace the misleading `#puCutBtn` (`HARD CUT / TAKE HELM`, which calls `plan_action("cut")` → `HOLDING` without claiming Helm) with explicit separate controls: **`Cut thrust`** (immediate bridge drive cut), **`Pause flight plan`**, **`Abort flight plan`** (confirmed), and **`Claim Helm`**.
5. **Unified Industrial Palette & Offline Typography:** Hybrid Graphite-Obsidian canvas (`#0B0F14` canvas, `#131D27` recessed rail, `#172531` opaque card) paired with STE-300 Section 8 contrast-verified accents (`> 9:1` text: `#F0F5FA`, `#B7C8D8`, `#79D7FF`, `#FFB6A5`, `#FFCC66`, `#E4DB89`, `#85E0B4`, `#8AA3B8` border), `3 px` focus ring, `>= 48×48` (`48 dp` Android) touch targets, zero scanlines/text glow/animated borders, mandatory shape+label+color double-encoding, and locally bundled SIL-OFL **IBM Plex Sans** (or Inter) alongside **Noto Sans Mono** (100% offline/ZeroTier safe).
6. **Real PU Capabilities Only:** Never fake absent prototype features (Bay B repair drone, per-compartment kPa bulkhead doors, `STOP REACTOR`, `POST /api/bridge/sync`, `RESET CONSOLE`). Wire Engineering/Damage to real subsystem/deck wear & maintenance jobs, and retain all live Living Sol systems as first-class views.

---

## 2. Sprint Dependency Graph & Delivery Status

| Sprint | Title | Status | Gate / Evidence |
| --- | --- | --- | --- |
| **A10.0** | Baseline, Full Surface Inventory & Prototype Mapping | **Complete** | [surface_inventory.json](a10_inventory/surface_inventory.json), `tools/audit_a10_inventory.py --verify`, matched Chrome baselines (`172.7 KiB` in `a10_inventory/baseline/`), `tests/test_a10_inventory_audit.py`. |
| **A10.1** | Canonical STE-300 Terminology, Lore Decisions & Excel Workbook | **Complete** | `data/copy/ste300_{bank,living_sol_additions,story_proposals,exceptions,migration_map,cases}.json`, `tools/ste300_check.py`, `tools/export_ste300_xlsx.py` (`build/ste300_review_workbook.xlsx`, 6 sheets), `docs/LORE_AND_COPY_GUIDE.md` v2, `tests/test_a10_ste300_vocabulary.py`. |
| **A10.2** | Unified Industrial Design System (Web + Godot + Android Tokens) | **Complete** | `cockpit/theme/shipos_tokens.json`, `expanse_tokens.gd`, `expanse_theme.gd` (IBM Plex Sans MSDF, `3 px` focus, zero scanlines), `web_cockpit/css/shipos_tokens.css`, `expanse.css`, `shipos_format.{js,gd}`, `shipos_components.js`, `design_system.html`, `tests/test_a10_design_system.py` + `cockpit/tests/test_a10_design_system.gd` (WCAG `>= 7.0:1` primary text, `>= 3.0:1` controls, `>= 48 px` touch, `0 px` overflow at `1280×720`/`390×844`/`200%`). |
| **A10.3a** | Web Operational Retrofit — Primary Bridge & Ceres Pilot (`/universe`) | **Complete** | 8:4 above-the-fold Sol navigation + right-hand mission/control rail, STE-300 sentence-case top bar & freshness pill (`Live` / `Stale · Age Xs` / `Reconnecting`), `Calculate route` ↔ `Recalculate route`, explicit `[EST.]` & offline consequence disclosure, honest `Flight plan approved`, consolidated `Cut thrust` (`#puCutBtn` fires `{type:'cut'}` immediately), `Pause flight plan`, confirmed `Abort flight plan` `<dialog>`, Observer `View only` disabled reasons, `Connection settings` modal, `tests/test_a10_web_ste300_retrofit.py` + A4/A5/A6/A8/H03/H04/PU39/PU40 live Chrome green. |
| **A10.3b** | Web Operational Retrofit — Remaining Stations, Legacy Pages & ShipOS | **Complete** | Real server-backed Hull & Subsystem Integrity schematic card (`#puHullSchematicCard`, SVG silhouette + 7 subsystems + wear + 6 decks, zero fabricated Bay B drone), STE-300 sentence-case `shell.js` (`Text 200%`, `Connection & pairing`, `Acknowledge alerts`, `Resync now`), `hub.js`, `engineering.js`, `term.js`, Creator `SIMULATED` badge + franchise display cleanup across `creator.html`/`creator_*.js` (CS-09 headings & wire IDs preserved), PU ShipOS readable `SUMMARY` first line (`pu_shipos.py`), `tests/test_a10_web_stations_and_shipos.py` + `test_s44`, `test_pu24`, `test_cs06/07/08/09`, `test_pu39`, `test_uat03` green. |
| **A10.4** | Native Godot & Android Parity + Signed `1.5.0-vc8` RC APK | **Complete (handset UAT open)** | Shared `data/copy/shipos_messages_en.json` synced 1:1 to `cockpit/assets/copy/shipos_messages_en.json` + `cockpit/shipos_messages.gd`, STE-300 button/label parity in `orbital_transfer_panel.gd`, `mobile_pu_hud.gd`, `readout_labels.gd`, `pu_client.gd`, `main_menu.gd`, `proving_packs_tab.gd`, Android touch floor raised to `>= 48×48 dp` (`G-03 101/101`, `PU-41 591/591`, `test_cockpit`, `test_a6m_touch_flight`, `test_a6m_m2_civilian_parity`, `test_a10_godot_android_parity 21/21`, RTX 3060 Vulkan `A7 27/27`), signed upgrade-compatible `1.5.0-vc8` RC APK built & verified on `/dev/shm` (`APK_INTEGRITY_OK`, `APK_MOBILE_HUD_OK 1.5.0`, signer `49fe466d...`, `shipos_messages_en.json` + `IBM Plex Sans` packaged; physical Android handset UAT remains OPEN). |
| **A10.5** | Tutorials, Contextual Help, Campaign & Worldbuilding Pass | **Complete** | Observable STE-300 tutorial & opener contract (`flight_lab/shakedown.py`, `cockpit/training_guidance.gd`, `flight_lab/universe/career_opener.py` -> `Longburn flip-and-burn` + sentence-case prompts/actions), display-only lore modernization (`Wick Yard`, `Wick-Hygiea Shipworks`, `Belt Yard Union`, `Longburn drive`) across `story_arcs.py`, `sol_hubs.py`, `quiet_lantern.py`, and `civilian_encounters.json` with all persistent IDs immutable; `tests/test_a10_tutorial_copy_parity.py`, `test_f01/02/04`, `test_sol_{last_shift,quiet_lantern,bread_and_water,a5_distinctive_sol}`, `test_s69_guided_shakedown`, and `tools.audit_scenarios --strict` (`50/50`) green. |
| **A10.6** | Central Message Registry, Context-Aware Lint & Full A10 Release Gates | **Complete (human & handset UAT open)** | [LIVING_SOL_A10_RELEASE_EVIDENCE.md](LIVING_SOL_A10_RELEASE_EVIDENCE.md): `data/copy/lint_review_queue.json`, `tools/lint_lore_copy.py` v2 (Web↔Godot `shipos_messages_en.json` SHA-256 sync + zero unsafe DOM sinks across all `web_cockpit/js/**/*.js`), full CI workflow wiring (`.github/workflows/ci.yml`), live Chrome `+40%` pseudoloc / `200%` text scale / RTL / zero franchise leak gate (`tests/test_a10_release_gates.py`), matched `after` visual proof bundle (`205.8 KiB`, `0` buttons `< 48 px`, `0 px` overflow), and Living Sol A4–A9 + Ceres midflight shakedown green. Human 2-second trial & physical handset UAT remain explicitly OPEN. |

---

## 3. A10.0 Measured Baseline Audit (`main` @ `14aa6e2`)

### 3.1 Automated Surface Inventory (`docs/persistent/a10_inventory/surface_inventory.json`)
Extracted deterministically via `python3 -m tools.audit_a10_inventory --generate && --verify`:

- **Web (`10` HTML pages):** `912` interactive controls total (`universe.html`: `263` ID controls, 100% of buttons mapped to direct JS refs, delegated `data-*` handlers, or `<form>`/`<dialog>` submit handlers).
- **Native Godot Desktop (`17` UI scripts):** `411` extracted UI controls across `main_menu.gd`, `settings_panel.gd`, `drydock_hangar.gd`, `hotas_wizard.gd`, `creation_suite_workspace.gd`, `helm.gd`, `instruments.gd`, `orbital_transfer_panel.gd`, `engineering_panel.gd`, `ops_panel.gd`, `command_panel.gd`, `tactical_panel.gd`, `comms_panel.gd`, `shipos_panel.gd`, `cic_holotable_overlay.gd`, `uat_checklist_drawer.gd`, `uat_feedback_overlay.gd`.
- **Android Companion (`2` scripts):** `38` extracted controls across `mobile_pu_hud.gd` and `mobile_flight_pad.gd`.
- **ShipOS PU Terminal (`flight_lab/universe/pu_shipos.py`):** `210` command verbs/aliases across status, watchbrief, portnews, freight, passengers, company, crewops, mining, industry, fleetops, drydock, and comms.
- **Tutorials & Authored Stories (`10` files):** `shakedown_00.json`, `tutorial_01.json`, `training_guidance.gd`, `contextual_guide.gd`, `cic_lesson_spotlight.gd`, `career_opener.py`, `last_shift.py`, `quiet_lantern.py`, `bread_and_water.py`, `civilian_encounters.json`.
- **Ceres Pilot Handler & Evidence Map:** `16` verified core rows covering Connection, Ship Select, Simple/Advanced, Claim/Release/Arm Helm, Cut Thrust, Calculate Route, Approve Plan (`behavior_unclear`), Pause Plan, Plan Cut (`behavior_unclear`), Abort Plan, Freight Lifecycle, Passenger Watch Brief, Dock Services, and ShipOS Backup.

### 3.2 Measured Chrome Visual & DOM Baseline (`seed=2026`, isolated `/dev/shm` world)
Captured via `python3 -m tools.capture_a10_baseline --out docs/persistent/a10_inventory/baseline --label before` (`0` console errors; `172.7 KiB` total across 3 matched PNGs):

| Viewport | Body Font | Visible Buttons | `< 48 px` Height | `< 44 px` Height | ALL-CAPS Buttons | Min Button Font | Overflow | Screenshot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Desktop `1440×900` (Bridge) | `15.2 px` (`Quicksand`) | `99` | `83` | `78` | `84` | `11 px` | `0 px` | [before_desktop_1440_bridge.png](a10_inventory/baseline/before_desktop_1440_bridge.png) |
| Desktop `1280×720` (Route) | `15.2 px` (`Quicksand`) | `103` | `100` | `98` | `88` | `11 px` | `0 px` | [before_desktop_1280_route.png](a10_inventory/baseline/before_desktop_1280_route.png) |
| Phone `390×844` (Portrait) | `15.2 px` (`Quicksand`) | `103` | `101` | `94` | `88` | `11 px` | `0 px` | [before_phone_390_portrait.png](a10_inventory/baseline/before_phone_390_portrait.png) |

### 3.3 Timed "2-Second Glance" Baseline Friction Notes (Ceres Starter Journeys)
Inspecting the captured baseline screenshots reveals the exact usability defects A10.2–A10.4 must eliminate:
1. **Orbital Map Pushed Below the Fold:** At `1440×900`, the Orbital Plot and flight controls are completely off-screen below stacked header bars, a `STATUS: NOMINAL` card, two full-width story dispatch bars, and the `CAREER OPENER · 0/5` strip.
2. **Header Clutter & Truncated Vessel Name:** Top bar shows developer jargon (`READY · RUNNING`, `WS v4 LIVE`, `CAPTAIN (HELM/NAV) (MEMBER)`) and clips `Hesper 01 · Lab Courier (` on both desktop and `390×844` phone portrait, where header buttons wrap to 4 rows.
3. **ALL-CAPS Overload & Uppercase Units:** `84–88` visible buttons are ALL-CAPS (`ACCEPT 450 KG RAW WATER ICE · 2,200 CR GROSS`, `SPLIT BRIDGE`, `TRADE & IND`, `COMPUTE TRANSFER PLANS`), violating STE-300 sentence case and SI unit casing (`kg`, `Cr`).
4. **Franchise Terms in Starter Opener:** Visible on first load: `"2. Epstein Flip-and-Burn"` and `"for the Tycho leg"`.
5. **Touch Target Deficit:** `83` of `99` visible desktop buttons and `101` of `103` visible phone buttons sit below the `48 px` STE-300 minimum target height (minimum `36 px` height, `11 px` font).
6. **Ambiguous / Premature Flight Actions:** `#puApproveBtn` (`APPROVE AUTONOMOUS PLAN`) hides offline execution & plan replacement and prints `"ship departing & executing offline!"` immediately on HTTP 200; `#puCutBtn` (`HARD CUT / TAKE HELM`) only pauses the plan into `HOLDING` without claiming Helm.

---

## 4. Human & Physical Handset Open Gates (Tracked Across A10)

- **Human 2-Second Readability Trial (Web + Native PC):** Open until Flax completes post-A10.6 glance & comfort sign-off.
- **Physical Android Handset UAT (`1.5.0-vc8` over `1.4.0-vc7`):** Open until Flax sideloads and flies on actual phone hardware over ZeroTier.
