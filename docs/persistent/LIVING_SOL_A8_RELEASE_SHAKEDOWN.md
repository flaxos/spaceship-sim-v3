# Living Sol A8 · End-to-End Release Shakedown & Honest Release Ledger

Baseline: `main` @ `eae3732` (PR #175 merged, A0–A7 + A6M automated & native PC gates passed).  
Release Candidate Version Marker: `1.4.0` (`versionCode 7`, package `com.flaxos.spaceshipsimv3`).  
Roadmap reference: [A8 — Vertical campaign integration, shakedown, release and handover](LIVING_SOL_ADVENTURES_ROADMAP.md#a8--vertical-campaign-integration-shakedown-release-and-handover).

> [!IMPORTANT]
> **Release Gate Status: AUTOMATED, NATIVE PC & PACKAGED APK GATES PASSED — FINAL RELEASE SIGN-OFF REMAINS OPEN PENDING HUMAN PC PLAYTEST & PHYSICAL ANDROID HANDSET UAT.**
> Synthetic touch, headless/Vulkan PC automation, and packaged APK resource tests do not substitute for physical handset sideloading or human play feel.

## 1. Continuous Fresh-to-Developed Vertical Career Proof (`tests/test_sol_a8_release_shakedown.py`)

Executed end-to-end on a single isolated disposable Sol save (`seed=2026`, `catalogue_hash == 9c514fb7...`, zero live PU mutation) both in fast CI mode and with live client drivers (`SOL_A8_CLIENTS=1`):

1. **Starter Local Freight & Authored Chain (*The Last Shift*):**
   - Started at `ceres_low_depot` on stock `hesper_01` (`lab_courier`, `epstein_torch`).
   - Accepted & loaded starter freight `ctr_ceres_water_01` (`450 kg` water-ice -> `ceres_high_depot`).
   - Launched `The Last Shift` (`ceres_last_shift`), answered `LAST_SHIFT_DISTRESS` with `assist`, undocked & flew Newtonian rendezvous (`> 17 km`) to Finch's wreck, salvaged `bbox_wreck_last_shift_finch`, returned to `ceres_low_depot`, decoded the black box (with `409 already_decoded` duplicate rejection), loaded `120 kg` machine parts, and delivered both parts & water-ice at `ceres_high_depot`.
   - Verified duplicate delivery rejection (`400 contract_status_blocks_trade:COMPLETED`, zero duplicate credits) and confirmed `ceres_high_depot` cargo rate rose `1.25×` (`25.0 -> 31.25 kg/s`) upon project commissioning.
2. **Return Freight & Explicitly Declined Optional Opportunity:**
   - Loaded `ctr_ceres_rations_return_03` (`250 kg` rations -> `ceres_low_depot`).
   - Received organic civilian follow-up offer (`RECORDER_CASE_NOTE`, Sal Ibarra · Harbour Records) and explicitly selected `decline` (`Close the records channel`). Verified clean dismissal, uninterrupted return arrival, and exact-once rations settlement (`+1,400 Cr`) with zero soft-lock.
3. **Earned Upgrade & Company Founding:**
   - Using legitimate earned credits, performed a real Drydock refit (`cargo_pod`) via live headless Godot **Main Menu -> Persistent Universe -> Trade** (`run_a2_rescue_yard.gd`), confirming real `cargo_cap_kg` increase persisted across server restart.
   - Founded `Sol Pioneer Freight` (`800 Cr` initial capital, assigned `hesper_01`).
4. **Offline Passenger Voyage, Forced `SIGKILL` Crash Recovery, Return Brief & Revisit Recognition:**
   - Boarded `CERES-ROT-OUT` (`ceres_low_depot -> ceres_high_depot`), opened Watch Brief, enabled Quiet Mode, approved `allow_offline_execution=True`, advanced mid-flight, booked arrival `refuel_main` (`120 kg`), and terminated the host process with **`SIGKILL`**.
   - Reopened the exact same SQLite DB -> `RECOVERY_REQUIRED` -> committed `FREEZE` recovery -> completed arrival offline at `ceres_high_depot`.
   - Verified **zero offline auto-spend** (wallet unchanged, booking waited at `READY_AT_BERTH`), Return Brief reported current berth & pending action, and `LAST_SHIFT_RETURN` recognized Finch's rescue (`status == "completed"`) while preserving the `1.25×` commissioned bay.
   - Confirmed the booked refuel via live **Chrome `/universe`** (`WS v4 LIVE`, Hub Bulletin, `STANDARD` career profile, zero JS errors) and disembarked passengers via live headless **Godot Main Menu -> Trade** (`PASS Main Menu join and native pax_disembark`), rejecting subsequent duplicate confirm/disembark (`409`) with `reconcile_ledger()["ok"] == True` and strictly monotonic watch-brief entries.
5. **Multi-Seat Authorization (`CAPTAIN` vs `CREW` vs `OBSERVER`):**
   - Verified `OBSERVER` received `403` on trade, ShipOS writes, Drydock refit, company `withdraw_capital`, and admin career-profile both before and after `SIGKILL` recovery.
   - Verified `CREW` received `403` on captain-only watch actions (`watch_requires_captain`), company `withdraw_capital`, and admin career-profile while lawfully reading telemetry and ShipOS `watchbrief`/`portnews`.
6. **Legacy Save Compatibility & 24-Hour Sustained NPC Economy Soak:**
   - Stripped `_pu_career_profile` from `universes.config_json` while keeping `PRAGMA user_version == 4` -> reopened cleanly with `career_profile == "STANDARD"`, continued an 18-hour soak (`24 h` total, `12` live NPC freighters), verified zero negative stocks, `phantom_replenishments == 0`, and `reconcile_ledger()["ok"] == True`.

## 2. Shakedown Defect Fixed During A8

- **Mobile HUD Observer Role Stale-Frame Race (`cockpit/mobile_pu_hud.gd`):** A8 regression testing caught a real race in `test_a6m_m2_civilian_parity`: `update_orbital_state()` stored the newly arrived observer orbital snapshot (`can_command_ship = false`) without calling `_update_voyage_status()`, leaving `_voyage_lbl` and `_helm_btn` (`VIEW ONLY`) stale until the following WebSocket telemetry frame. Fixed by immediately invoking `_update_voyage_status(_pu_client.is_online_fresh())` inside `update_orbital_state()`; verified green across `test_a6m_m2_civilian_parity`, `test_a6m_touch_flight`, `G-03`, and packaged `1.4.0-vc7` APK tests.

## 3. Honest Release Verification Matrix

| Category | Scope & Exact Command / Artifact | Observed Result |
| --- | --- | --- |
| **Automated CI & Vertical Shakedown** | `SOL_A8_CLIENTS=1 python3 -m unittest tests.test_sol_a8_release_shakedown -v` + CI mode `test_sol_a8_release_shakedown`, `test_sol_a7_cinematic`, `test_sol_a6_career_depth_and_balance`, `test_a6m_touch_flight`, `test_a6m_m2_civilian_parity`, `test_g03_android_companion`, `test_h01_ci_workflow` | **PASS.** Continuous vertical career (`29.98 s` live Chrome + Godot), A6 5-seed + 5-day soak, A6M touch parity (`3/3`), A7 provenance (`2/2`), CI gate checks green. |
| **Original Modes Regression (Training, Sandbox, Replay, Creator)** | `tests.test_flight`, `test_assist`, `test_docking`, `test_gravity`, `test_scenarios`, `test_replay`, `test_fleet`, `test_cs09_plain_english_creator`, `test_track_j_spatial_creator_phase_c`, `tools.lint_lore_copy`, `tools.audit_scenarios --strict`, `node --check web_cockpit/js/pages/universe.js` | **PASS.** All training/sandbox/fleet/Creator suites green; `LORE COPY LINT OK`; `50/50` scenarios `<= 14,911 B`. |
| **Native PC Headless & Live GPU Vulkan (`Godot 4.4.1`, RTX 3060)** | `test_cockpit.gd`, `test_cs08_replay_director_and_menu_ui.gd`, `test_g03_mobile_pu_companion_ui.gd` (`101/101`), `test_pu41_cockpit_parity_ui.gd` (`591/591`), `DISPLAY=:0` `test_a7_cinematic_menu.gd` (`27/27`, live `VideoStreamTheora`), `run_a5_hub_visual_proof.gd` (`59.9–60.0 FPS`, `p50 16.58–16.81 ms`, `p95 20.89–22.93 ms`) | **PASS.** Baseline RTX 3060 Vulkan frame timings recorded cleanly for A9 before/after comparison. |
| **Local Checkpoint Performance (Tracked Open Target)** | `python3 -m unittest tests.test_h02_save_and_economy_perf -v` | **4/5 PASS · Local `80 ms` target OPEN.** Local 105-NPC checkpoint median measured **`96.3 ms`** (`>= 80.0 ms` local target; `< 120.0 ms` CI budget; improved from `143.8 ms` on A4). Not masked or altered. |
| **Signed Upgrade-Compatible Android RC APK (`1.4.0-vc7`)** | `TMPDIR=/dev/shm python3 -m tools.export_android_apk --upgrade-from build/release/spaceship-sim-v3-1.3.0-android-arm64-vc6.apk` | **PASS (host packaging & synthetic touch).** Untracked `build/release/spaceship-sim-v3-1.4.0-android-arm64-vc7.apk` (`61,855,907 B`, SHA-256 `cd32832824bea19930d618de138f973e0920a73ac0eee1f249dbfbe842c65e04`), package `com.flaxos.spaceshipsimv3`, `versionCode 7`, `versionName 1.4.0`, matching signer `49fe466d...`, `APK_INTEGRITY_OK missing_preloads=0 cl_clean=true`, `APK_MOBILE_HUD_OK 1.4.0`. |
| **Physical Android Handset UAT** | Sideload `1.4.0-vc7` over existing install, ZeroTier 4G/Wi-Fi connect, touch flight/dock, A7 poster menu, notch/keyboard comfort | **NOT RUN · OPEN.** Required before final release sign-off. |
| **Human PC Playtest & HOTAS UAT** | Human solo/co-op career pacing, A7 cinematic aesthetic sign-off, manual flight & HOTAS hardware feel | **NOT RUN · OPEN.** Required before final release sign-off. |

## 4. Launch & Human / Handset UAT Checklist (Usual Checkout: `~/games/spaceship-sim-v3`)

### Desktop Launch (from `~/games/spaceship-sim-v3`)
- **Native Cockpit + Main Menu (with A7 opening sequence):** `make cockpit` (or `godot --path cockpit`)
- **Connect to Existing Live PU:** Select `PERSISTENT UNIVERSE` in Main Menu or open Chrome at `http://127.0.0.1:8770/universe` (existing live server & `~/.local/share/spaceship-sim-v3/` saves remain untouched).
- **Start Fresh Isolated Playtest PU (optional, disposable):** `python3 -m flight_lab.universe.server --db /tmp/uat_sol.db --port 8780`

### Prioritized Human & Physical Handset UAT Checklist
1. **A7 Opening & Menu Feel (PC):** Launch `make cockpit`, watch `IRON IN THE DUST`, verify immediate tab switching, test `MUTE INTRO`, `REDUCED FLASH`, `REDUCED MOTION`, and `SKIP INTRO`, then launch `Act I · M1` or `PERSISTENT UNIVERSE` and return to menu.
2. **Android Sideload Upgrade (`1.4.0-vc7`):** Install `build/release/spaceship-sim-v3-1.4.0-android-arm64-vc7.apk` directly over existing `1.3.0-vc6` (confirm zero uninstall needed and visible `1.4.0` marker), connect over ZeroTier, check notch/safe-area margins, test Orbital map pan/pinch, route approval, momentary touch Helm (`CLAIM HELM -> ARM -> UNDOCK`), Comms reply, and `OBSERVER` view-only lock.
3. **First-Hour & Career Pacing (PC + Phone Check-In):** Accept local Ceres water-ice freight, answer Mara's dispatch (*The Last Shift*), confirm active-time comfort & net profit feel, check Return Brief after stepping away, and test `RELAXED` vs `STANDARD` coaching if desired.
4. **Prioritized Post-RC Friction / Follow-Ups:**
   - Local 105-NPC checkpoint median (`96.3 ms` vs `80 ms` local target) on high-utilization SSD.
   - Intermittent Orbital view frame hitches under sustained 105-NPC load.
   - Physical HOTAS hot-unplug/replug and multi-device human co-op session sign-off.
