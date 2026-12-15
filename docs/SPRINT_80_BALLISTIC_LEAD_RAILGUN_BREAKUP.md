# Sprint 80 — Ballistic Lead Pip, Railgun Punch, Precision Subsystem Aiming & Kill Breakup VFX

**Status:** Complete (Automated, Live RTX 3060 + Chrome Proof & Multi-Process Smokes Verified; Human Playtest & Physical Dual-VKB Open)  
**ADR:** `ADR-074`  
**Branch:** `antigravity/sprint-80-ballistic-lead-railgun-breakup` (branched from clean `main` @ `05e03ef`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all Wire v=3 protocol keys, scenario IDs, multi-crew rules, Fog-of-War, and `sector_sandbox_v2` idle snapshot `<= 15,000 B`.

---

## Deliverables

### 1. Precision Subsystem Aiming, Authoritative Lead Telemetry & Kill Breakup Events (`flight_lab/{policy,fleet,simulation,balance}.py`)
- Add `PRECISION_BORE_CONE_RAD` (`~1.80°`) and `PRECISION_DAMAGE_MULT` (`1.35×`) plus `forward_boresight_solution()` in `flight_lab/policy.py` (preserving exact `forward_boresight()` return contract).
- When `target_subsystem` is set (`drive_a`, `reactor`, `pd_turret`, `sensors`, `radiators`, `rcs_quad`):
  - Fixed railgun shots aligned within `<= 1.80°` (or active tracking-gimbal shots) receive `precision=True` (`+35%` component damage & guaranteed subsystem hit); shots outside `1.80°` fall back cleanly to standard hull hit (`precision=False`).
  - Guided salvos fired under Solid Fire-Control Lock (`fc_state == "LOCKED"`) inherit `precision=True` (`+35%` component damage).
- Emit optional combat-only boresight telemetry (`boresight_precision`, `boresight_lead_pos_m`, `boresight_tof_s` — omitted when idle for 0 B sandbox overhead).
- Enrich `target_subsystem_hit` (`precision`, `health_after`, `damage`) and `target_neutralized` (`kill_kind`, `position_m`, `velocity_mps`) across both contact and ship-vs-ship hits.
- Clean up the final off-lore title string in `flight_lab/balance.py:26` (`"Hardcore Belt Spacer"`, keeping key `"belter_hardcore"` intact).

### 2. Glowing 3D Ballistic Lead Pip, Reticle Hit-Marker & Target Subsystem 5-Bar Card (`cockpit/instruments.gd`, `cockpit/helm.gd`)
- Upgrade boresight lead visualization: dashed lead-tether from target diamond to a **glowing Lead Pip** displaying slug flight time (`TOF 0.4s`), dynamic convergence brackets (`AMBER` approaching → `EMERALD FIRE` `<= 2.6°` → pulsing `CYAN/EMERALD PRECISION · <SUBSYS>` `<= 1.8°`).
- Add **Crosshair Hit-Confirmation Marker** (`hud_rects["hit_marker"]`): crisp angled `×` tick around `nose` (`0.65 s` fade) + color-coded tag (`HIT · DRIVE A`, `PRECISION · REACTOR -45%`, `KILL · REACTOR BREACH`) triggered strictly by authoritative `target_subsystem_hit` and `target_neutralized` events.
- Add compact **Target Subsystem 5-Bar HUD Card** (`hud_rects["target_subs_card"]`) below Selected Contact status whenever a hostile contact has solid `LOCKED` sensor telemetry (`DRV`, `RCT`, `PDC`, `SNS`, `RAD` health bars + amber highlight on active `[7]` target subsystem; respects Fog-of-War & zero overlap across `1280×760` & `1920×1080` at `1.00×` & `1.45×`).

### 3. Railgun Physicality, Multi-Stage Ship Kill Breakup VFX & Procedural Audio (`cockpit/{flight_view,sound_engine}.gd`, `cockpit/vfx/combat_vfx.gd`)
- **Railgun Discharge Punch:** Damped backward camera recoil impulse (`_recoil_kick`) + micro-pitch jolt, brief bright cyan-white spinal muzzle flash `OmniLight3D` illuminating cockpit & nose, elongated ionized wake beam, and electromagnetic crack audio.
- **Multi-Stage Ship Kill Breakup & Debris Field:** On `target_neutralized`, spawn at the exact destroyed vessel's 3D world position & momentum:
  1. Blinding HDR reactor core flash + expanding shockwave ring + dynamic `OmniLight3D` flash.
  2. Pooled `MultiMeshInstance3D` tumbling fractured hull plates inheriting the dead ship's velocity + radial scatter, plus venting plasma sparks.
  3. Dead vessel visually shifts to scorched tumbling derelict + sub-bass detonation boom & hit-confirm tactile thump in `SoundEngine`.

### 4. Web Cockpit `/ops` Precision Hit & Kill Feed Parity (`web_cockpit/js/pages/ops.js`)
- Display precision hit status (`PRECISION HIT · Drive A (OFFLINE)`), kill kind (`REACTOR BREACH` / `MOBILITY KILL` / `HULL SHATTER`), and clean readable feedback inside the existing `role="status"` Ops combat feed.

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`283/283` OK, including `tests/test_s80_ballistic_lead_and_breakup.py`).
- [x] All 16 headless Godot suites pass 100% (including `cockpit/tests/test_s80_lead_hitmarker_breakup.gd` `46/46` checks).
- [x] Live RTX 3060 + Chrome proof (`tools/combat_feel_breakup_proof.py`) proves precision subsystem aiming, glowing lead pip, crosshair hit-marker, Target Subsystem 5-bar card, recoil/muzzle flash, MultiMesh kill breakup explosion, and live Web `/ops` parity; all 5 rendered PNGs visually inspected with zero overlap/clipping and zero console errors.
- [x] Regression smokes (`make web-smoke`, `make expanse-smoke`, `make fleet-smoke`) pass (`3/3`).
- [x] `ROADMAP.md`, `TEST_EVIDENCE.md`, and `docs/SPRINT_80_BALLISTIC_LEAD_RAILGUN_BREAKUP.md` updated cleanly; ready for PR #14 merge onto clean `main`.
- [ ] Human combat feel playtest (`python3 -m flight_lab.launch --knife-fight`) & Physical Dual-VKB HOTAS verification (open).
