# Sprint 83 — 1:1 Combat & Scale Tuning, Scenario Polish & Full RTX 3060 Acceptance

**Status:** Complete (Automated, 36,000-Tick Soak, RTX 3060 `HIGH`/`ULTRA` Benchmarks, Visual/Chrome Proof & All 5 Multi-Process Smokes Verified; Human UAT & Physical Dual-VKB Open)  
**ADR:** `ADR-077`  
**Branch:** `antigravity/sprint-83-combat-scale-tuning-acceptance` (branched from clean `main` @ `901589a`)  
**Phase:** Completes **Phase 18 — Visceral Tactical Combat & True 1:1 Realistic Scale** (`Sprints 79–83`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve Wire v=3 protocol compatibility & `sector_sandbox_v2` idle frame budget (`<= 15,000 B`), Fog-of-War, multi-crew authority, existing campaign/salvage unit test contracts, and `<= 75 MiB` total 3D asset binary budget.

---

## Deliverables

### 1. Velocity-Aligned 1:1 Projectiles, Multi-Ship Salvos, Muzzle Beams & GPU Particles (`ADR-077`)
- **`flight_lab/fleet.py` & `flight_lab/pdc.py`:**
  - Emit quantized combat-only `"projectile_dirs"` and `"salvo_dirs"` arrays in snapshots strictly when active projectiles/salvos exist (**0 B** overhead when idle on `sector_sandbox_v2`).
  - Unify multi-ship `other_ship.salvos` visibility (`_iter_visible_salvos`), 1-decimal position quantization, and `24`/`16` pool caps matching `FlightView`, plus hull-proportional `muzzle_offset_m = hull_length * 0.44` so `40 mm` `pdc_tracer` streams spawn cleanly outside `28–108 m` hulls.
- **`flight_lab/server.py`:** Prevent periodic maintenance keyframes (`deltas_since_keyframe >= KEYFRAME_INTERVAL`) from raising `FrameError("line too long")` during dense 4-ship `squadron_2v2_01` bursts when compact delta frames fit cleanly inside `MAX_LINE_BYTES` (`16,384 B`).
- **`cockpit/flight_view.gd` & `cockpit/vfx/combat_vfx.gd`:**
  - Align `_proj_meshes` and `_salvo_meshes` along true 3D flight velocity trajectories (`projectile_dirs` / `salvo_dirs` + displacement fallback) with distance-compensated readability scaling (preserving `1:1` `2.4 m` 70 mm rocket size inside `900 m` close range).
  - Scale `_fx_beam`, `_muzzle_flash_light`, and `combat_vfx` particle quads (`0.55–1.15 m`) + mount offsets dynamically per `hull_id` across `28 m` Kestrel to `108 m` Bastion, plus add `clear_transient_fx()` / `reset_vfx()` across scenario resets.

### 2. Scenario 1:1 Clearances & Engagement Pacing Polish
- **Resolve ship-to-ship mesh overlap (`campaign_m07.json`, `campaign_m13.json`):** Position `mule_tug` (`58 m × 20 m`) cleanly abeam `rocinante` (`46 m × 12 m`) at `[4.0, -24.0, 0.0]` (`+8.0 m` wingtip-to-wingtip vacuum separation within `35.0 m` umbilical grapple range).
- **Tune close-quarters 1:1 tactical pacing (`knife_fight_01.json`):** Set `corsair_raider` (`standoff_m = 1100.0`) & `jackal_skiff` (`standoff_m = 950.0`) and opening ranges (`3.2–3.45 km`) so Valkyrie Pass closes decisively into `40 mm` PDC flak/strafe and boresight railgun range.

---

## Exit Gate

- [x] `flight_lab/{pdc,fleet,server}.py` & `cockpit/{flight_view,vfx/combat_vfx}.gd` 1:1 combat VFX, directional tracer alignment & Wire v=3 peak-combat resilience verified
- [x] Scenario 1:1 clearances (`0` ship-to-ship overlaps across all manifests) & `knife_fight_01` engagement pacing verified (`tests/test_s83_combat_scale_acceptance.py` `3/3` OK, `cockpit/tests/test_s83_1to1_combat_tuning.gd` `11/11` PASS)
- [x] `python3 tools/verify_assets_hd.py` (`22` GLBs, `15` PBR textures = `27.705 MiB <= 75.0 MiB`) & full Python suite (`python3 -m unittest discover -s tests`: **`294/294` OK** in `158.344 s`) pass
- [x] All **19** headless Godot suites pass (`19/19` PASS)
- [x] Accelerated `36,000`-tick soak (`1.3171 ms` p99 `<= 8.0 ms`, `0.104 MiB` heap growth, `90.71%` Wire v=3 saved) & live RTX 3060 `1920×1080` VSYNC_DISABLED GPU benchmarks pass: **`141.3 FPS` `HIGH`** (`>= 120`) and **`98.6 FPS` `ULTRA`** (`>= 90`)
- [x] Live RTX 3060 + multi-crew Chrome proof (`DISPLAY=:0.0 python3 tools/combat_scale_proof.py`): **`SPRINT_83_PROOF_PASS`** (`252.2 FPS` uncapped combat bench; `4` Vulkan Forward+ renders + `2` Chrome `/ops` & `/engineering` multi-crew screenshots inspected cleanly with zero errors & zero overflow)
- [x] All 5 multi-process/browser regression smokes pass (`make fleet-smoke`, `make scenario-smoke`, `make tactical-browser-smoke`, `make web-smoke`, `make expanse-smoke`)
- [x] `DECISIONS.md` (`ADR-077`), `ROADMAP.md` (Phase 18 complete), and `TEST_EVIDENCE.md` updated cleanly
- [ ] Human combat/docking/salvage/multi-crew playtest sign-off (`./play.sh` / `--knife-fight` / `--salvage-job` / `--crew-shakedown`)
- [ ] Physical Dual-VKB HOTAS hardware verification
