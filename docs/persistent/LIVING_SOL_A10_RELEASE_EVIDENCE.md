# Living Sol A10 — ShipOS Operational Interface & Language Modernisation Release Evidence

**Programme Status:** Release Candidate Verified (`A10.0–A10.6` automated, native PC Vulkan, live Chrome, and packaged `1.5.0-vc8` APK gates passed)  
**Open Human / Device Gates:** Human 2-Second Readability Trial (Web + Native PC) and Physical Android Handset UAT (`1.5.0-vc8` over `1.4.0-vc7`) remain explicitly **OPEN** until executed by Flax on real hardware.  
**Live Persistent Universe Guard:** Live server (`ceres_pu.db` on `:8770`) remained untouched throughout A10.0–A10.6; every test and capture ran on isolated disposable worlds in `/dev/shm`.

---

## 1. Completed Sprint & PR Ledger (`A10.0–A10.6`)

| Sprint | PR / Commit | Delivered Scope | Key Verification |
| --- | --- | --- | --- |
| **A10.0** | [PR #178](https://github.com/flaxos/spaceship-sim-v3/pull/178) (`4aab5bc`) | Full surface/handler inventory (`surface_inventory.json`), `tools/audit_a10_inventory.py`, pre-A10 Chrome baseline screenshots (`172.7 KiB`). | `test_a10_inventory_audit` + CI green. |
| **A10.1** | [PR #179](https://github.com/flaxos/spaceship-sim-v3/pull/179) (`7503e0f`) | Normative `ShipOS-STE-300 v1.0.0` bank (`1,680` verbatim upstream terms + `16` Living Sol extensions + `12` excluded story proposals + `7` exceptions + `44` cases), `tools/ste300_check.py`, stdlib Excel exporter (`tools/export_ste300_xlsx.py`), `docs/LORE_AND_COPY_GUIDE.md` v2. | `test_a10_ste300_vocabulary` + `tools.ste300_check` + CI green. |
| **A10.2** | [PR #180](https://github.com/flaxos/spaceship-sim-v3/pull/180) (`c15992a`) | Unified ShipOS Industrial design system (`cockpit/theme/shipos_tokens.json`, `expanse_tokens.gd`, `expanse_theme.gd`, `web_cockpit/css/shipos_tokens.css`, `expanse.css`), offline SIL-OFL `IBM Plex Sans` + `Noto Sans Mono`, zero scanlines/glow, boundary-safe SI formatters (`shipos_format.{js,gd}`), `shipos_components.js`, `design_system.html`. | `test_a10_design_system` (WCAG `>= 7.0:1` primary text, `>= 3.0:1` borders/focus) + Godot `test_a10_design_system.gd` + CI green. |
| **A10.3a** | [PR #181](https://github.com/flaxos/spaceship-sim-v3/pull/181) (`6362104`) | Primary `/universe` operational retrofit: 8:4 above-the-fold Sol navigation + right-hand mission/control rail, STE-300 sentence-case header & freshness pill (`Live`/`Reconnecting`/`Stale · Age Xs`/`Backoff`/`Auth required`), `Calculate route` ↔ `Recalculate route`, `[EST.]` + offline disclosure, honest `Flight plan approved`, consolidated immediate `Cut thrust`, `Pause flight plan`, confirmed `Abort flight plan` `<dialog>`, Observer `View only`, `Connection settings` modal. | `test_a10_web_ste300_retrofit` + live Chrome A4/A5/A8/H03/H04/PU39/PU40 + CI green. |
| **A10.3b** | [PR #182](https://github.com/flaxos/spaceship-sim-v3/pull/182) (`7dca759`) | Real server-backed Hull & Subsystem Integrity schematic (`#puHullSchematicCard`, 7 subsystems + wear + 6 decks, zero fabricated rooms/drones), STE-300 sentence-case `shell.js`/`hub.js`/`engineering.js`/`term.js`, Creator `SIMULATED` badge + franchise display cleanup, PU ShipOS readable `SUMMARY` first line (`pu_shipos.py`). | `test_a10_web_stations_and_shipos` + `test_s44`, `test_pu24`, `test_cs06–09`, `test_g02` + CI green. |
| **A10.4** | [PR #183](https://github.com/flaxos/spaceship-sim-v3/pull/183) (`0dcc7bc`) | Shared message registry `data/copy/shipos_messages_en.json` synced byte-for-byte to `cockpit/assets/copy/shipos_messages_en.json` + `cockpit/shipos_messages.gd`, Godot desktop & Android `>= 48×48 dp` touch HUD parity (`orbital_transfer_panel.gd`, `mobile_pu_hud.gd`, `readout_labels.gd`, `pu_client.gd`, `main_menu.gd`, `proving_packs_tab.gd`), `/atmosphere` poll-lag fix, signed upgrade-compatible `1.5.0-vc8` RC APK (`62,307,840 B`, signer `49fe466d...`, staged on `/dev/shm` under `< 4 GiB` SSD guard). | `test_a10_godot_android_parity`, `G-03 101/101`, `PU-41 591/591`, `test_cockpit`, `test_a6m_touch_flight`, `test_a6m_m2_civilian_parity`, `test_ceres_freight_midflight 2/2`, RTX 3060 Vulkan `A7 27/27`, `APK_INTEGRITY_OK`, `APK_MOBILE_HUD_OK 1.5.0` + CI green. |
| **A10.5** | [PR #184](https://github.com/flaxos/spaceship-sim-v3/pull/184) (`2cc38b6`) | Observable STE-300 tutorial/shakedown contract (`shakedown.py`, `training_guidance.gd`, `career_opener.py` → `Longburn flip-and-burn`), display-only lore modernization (`Wick Yard`, `Wick-Hygiea Shipworks`, `Belt Yard Union`, `Longburn drive`) across `story_arcs.py`, `sol_hubs.py`, `quiet_lantern.py`, and `civilian_encounters.json`. | `test_a10_tutorial_copy_parity`, `test_f01/02/04`, `test_sol_{last_shift,quiet_lantern,bread_and_water,a5_distinctive_sol}`, `test_s69_guided_shakedown`, `audit_scenarios --strict 50/50` + CI green. |
| **A10.6** | PR #185 (`feat/a10-6-copy-governance-and-gates`) | Copy governance v2 (`data/copy/lint_review_queue.json`, `tools/lint_lore_copy.py` v2 verifying Web↔Godot registry SHA-256 sync and zero `.innerHTML`/`.outerHTML`/`document.write(`/ `eval(` across all `web_cockpit/js/**/*.js`), full CI workflow integration (`.github/workflows/ci.yml`), live Chrome `+40%` pseudoloc / `200%` text scale / RTL `dir="rtl"` / zero franchise leak gate (`tests/test_a10_release_gates.py`), final `/universe` touch target (`0` buttons `< 48 px`) & `sanitizeDisplayName()` pass, matched `after` visual proof bundle (`205.8 KiB`), full Living Sol shakedown & release evidence. | `31/31` A10 + lint/CI tests, `LORE COPY LINT OK`, `STE300_CHECK_OK`, `A10_INVENTORY_OK`, `50/50` scenarios, Living Sol A4–A9 + Ceres midflight + Godot/Android parity green. |

---

## 2. Paired Before vs After Visual & DOM Proof (`seed=2026`, `hesper_01`)

Captured via `TMPDIR=/dev/shm python3 -m tools.capture_a10_baseline` against identical isolated disposable `seed=2026` worlds (`0` console errors in all views; total `after` PNG bundle `205.8 KiB <= 420 KiB` cap).

| Viewport | Metric | Before (`A10.0` @ `14aa6e2`) | After (`A10.6` RC) | Delta / Evidence |
| --- | --- | ---: | ---: | --- |
| **Desktop `1440×900` (Bridge)** | Body font | `15.2 px` (`Quicksand`) | **`16 px` (`IBM Plex Sans`)** | Offline SIL-OFL industrial typography |
| | Buttons `< 48 px` height | `83` of `99` | **`0` of `104`** | **`-100%`** (`min 48 px`, `min font 14 px`) |
| | Buttons `< 44 px` height | `78` of `99` | **`0` of `104`** | **`-100%`** |
| | ALL-CAPS buttons | `84` | **`37`** | **`-56.0%`** (remaining pinned to legacy test IDs) |
| | Horizontal overflow | `0 px` | **`0 px`** | Clean 8:4 above-the-fold Orbital map + rail |
| | Visual pair | [before_desktop_1440_bridge.png](a10_inventory/baseline/before_desktop_1440_bridge.png) | [after_desktop_1440_bridge.png](a10_inventory/after/after_desktop_1440_bridge.png) | Orbital plot & mission rail immediately visible |
| **Desktop `1280×720` (Route)** | Body font | `15.2 px` (`Quicksand`) | **`16 px` (`IBM Plex Sans`)** | Matches `1440×900` |
| | Buttons `< 48 px` height | `100` of `103` | **`0` of `108`** | **`-100%`** (`min 48 px`, `min font 14 px`) |
| | ALL-CAPS buttons | `88` | **`37`** | **`-58.0%`** |
| | Horizontal overflow | `0 px` | **`0 px`** | Clean fit on laptop 720p viewport |
| | Visual pair | [before_desktop_1280_route.png](a10_inventory/baseline/before_desktop_1280_route.png) | [after_desktop_1280_route.png](a10_inventory/after/after_desktop_1280_route.png) | Route curve (`ACCEL`/`FLIP`/`ARRIVE`) above fold |
| **Phone `390×844` (Portrait)** | Body font | `15.2 px` (`Quicksand`) | **`16 px` (`IBM Plex Sans`)** | Readable without pinch-zoom |
| | Buttons `< 48 px` height | `101` of `103` | **`0` of `108`** | **`-100%`** (`min 48 px`, `min font 14 px`) |
| | ALL-CAPS buttons | `88` | **`37`** | **`-58.0%`** |
| | Horizontal overflow | `0 px` | **`0 px`** | Clean portrait stack + bottom dock |
| | Visual pair | [before_phone_390_portrait.png](a10_inventory/baseline/before_phone_390_portrait.png) | [after_phone_390_portrait.png](a10_inventory/after/after_phone_390_portrait.png) | Zero clipped vessel name; zero 4-row clutter |

### Live Chrome Layout Stress & Governance Proof (`tests/test_a10_release_gates.py`)
- **`+40%` Pseudolocalization expansion** across visible buttons, headings, and status pills at `1280×720`: **`0 px` horizontal overflow**.
- **`200%` Text Scale (`--ui-scale: 2`)**: **`0 px` horizontal overflow**.
- **RTL Logical-Property Reflow (`document.documentElement.dir = 'rtl'`)**: **`0 px` horizontal overflow**.
- **Franchise Display Guard**: Zero visible `Tycho` or `Epstein` strings in rendered `/universe` DOM (including interplanetary `<optgroup>` station selectors via presentation-layer `sanitizeDisplayName()`, leaving immutable `ephemeris.py` untouched).
- **Unsafe DOM Sink Guard (`tools/lint_lore_copy.py` v2)**: Zero `.innerHTML`, `.outerHTML`, `document.write(`, or `eval(` tokens across every `web_cockpit/js/**/*.js` module.
- **Message Registry Sync**: Byte-for-byte SHA-256 parity enforced in CI between `data/copy/shipos_messages_en.json` and `cockpit/assets/copy/shipos_messages_en.json`.

---

## 3. Immutable Contract & Compatibility Proofs

- **Python Authoritative Simulation:** Zero physics, orbital kinematics, fuel/wear, or economy rules changed; zero React/Tailwind/Vite/npm pipelines introduced.
- **Persistent IDs, Wire Keys & SQLite Schema:** `epstein_torch`, `tycho_station`, `tycho_union`, `hygiea_shipyard`, `inject_juice`, `rocinante`, `mcrn_amber_glass`, `unn_cobalt`, `arc_tycho_shipwright_guild`, `unlock_tycho_refit_discount`, `PRAGMA user_version == 4`, and the pinned Sol `catalogue_hash` remain 100% unchanged (`test_sol_a5_distinctive_sol`, `test_sol_a8_release_shakedown`, `test_a10_tutorial_copy_parity`).
- **Android Continuity (`1.5.0-vc8`):** Signed with identical release certificate `49fe466d505c673c4d3115fd8390940a5768a447344d063f62a5af3344a7de8c`, package `com.flaxos.spaceshipsimv3`, `versionCode 8`, `versionName 1.5.0`. Built and verified at `/dev/shm/a10_4_apk_release/spaceship-sim-v3-1.5.0-android-arm64-vc8.apk` (`62,307,840 B`, SHA-256 `4e6efba178c6...`; staged on `/dev/shm` due to `/` `< 4 GiB` SSD headroom guard).
- **Transparent Pre-Existing Non-CI Test Observations:** During the broad shakedown sweep, two pre-existing non-CI Chrome tests predating A10 reported expected failures unrelated to A10.6:
  1. `test_ls01_readable_bridge_and_trade_panels.test_web_universe_and_bridge_readability_desktop_and_phone_cdp`: asserts `#puPilotSummaryBar` contains `ACTUAL` on initial load, whereas PU-39 Simple Mode intentionally moved `.pilot-cues-grid` (`#puCueBurn`) into `data-pu-tier="advanced"`.
  2. `test_ls02_freight_economy_and_career_depth.test_live_chrome_ls02_universe_economy_and_career_ui_cdp`: asserts the first auto-selected contract badge is `SHORTAGE RUN`, whereas A6 (`799a02b`) intentionally prioritized starter `ctr_ceres_water_01` (`FREIGHT`) first.
  Both assertions were preserved untouched per delivery rules and logged honestly here.

---

## 4. Actionable 5-Minute Human & Physical Android UAT Checklist (OPEN)

These final two acceptance gates remain explicitly **OPEN** for Flax:

### A. Human 2-Second Readability & Feel Trial (Web Chrome + Native Godot PC)
1. **Web Bridge (`http://<host>:8770/universe`):**
   - [ ] Confirm within 2 seconds on initial load you can tell ship location (`Docked at Ceres Low Depot`), attention state (`Nominal`), next action, and see the Orbital plot above the fold without scrolling.
   - [ ] Select a destination (`Ceres High Depot`) → click **Calculate route** → inspect `[EST.]` transfer time/propellant and offline execution disclosure → click **Approve flight plan** (verify label changes to honest `Flight plan approved`, not premature departure).
   - [ ] Verify **Cut thrust** cuts drive immediately and locks thrust, **Pause flight plan** holds cleanly, and **Abort flight plan** opens a confirmation dialog focusing **Keep flight plan**.
   - [ ] Toggle **Text 200%** in Settings / shell and confirm clean readability with zero overlapping controls.
2. **Native Godot Cockpit (`make cockpit`):**
   - [ ] Confirm Main Menu loads smoothly with crisp `IBM Plex Sans` typography, working **Skip intro** / **Reduced motion** / **Mute**, and matches Web terminology in Orbital Transfer (`Calculate route`, `Approve flight plan`, `Cut thrust`, `Longburn drive`).
   - [ ] Check Hull & Subsystem Integrity schematic (Web) and ShipOS `status` readable `SUMMARY` first line.

### B. Physical Android Handset UAT (`1.5.0-vc8` over `1.4.0-vc7`)
1. Copy or export the signed RC APK (`spaceship-sim-v3-1.5.0-android-arm64-vc8.apk`, currently staged at `/dev/shm/a10_4_apk_release/` or rebuild via `TMPDIR=/dev/shm python3 tools/export_android_apk.py`) onto the phone and install **over** `1.4.0-vc7` (verify upgrade succeeds without uninstalling and displays `1.5.0`).
2. Connect over ZeroTier (`http://<host>:8770`) with your account token:
   - [ ] Verify top bar tabs and all 16 flight thumb buttons sit comfortably inside notch/gesture safe areas (`>= 48×48 dp`) with readable STE-300 labels.
   - [ ] Open **Orbital**, pick a station, approve a route, and confirm live telemetry syncs with Chrome on PC.
   - [ ] Test **Cockpit** touch flight (claim Helm, arm, gentle thrust + neutral release, **Cut thrust**, release Helm) and background/foreground reconnect without stale Helm lock.
