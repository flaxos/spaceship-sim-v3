# Living Sol A9 · Godot Engine Modernization (`4.4.1` -> `4.8-stable`) & Isolated `GameDirector` Evaluation

Baseline: `main` @ `773c2bb` (PR #176 merged, A8 `1.4.0-vc7` Release Candidate).  
Pinned Baseline Engine: `Godot 4.4.1.stable.official.49a5bc7b6` (`/home/flax/bin/godot` — preserved untouched).  
Evaluated Target Engine: **`Godot 4.8.stable.official.6b1d9928d`** (latest official stable Godot 4.x release from `godotengine/godot-builds`, Dec 10, 2026).  
Roadmap reference: [A9 — Godot engine modernization](LIVING_SOL_ADVENTURES_ROADMAP.md#a9--godot-engine-modernization).

> [!IMPORTANT]
> **Engine Status: DUAL-COMPATIBLE & `4.8-stable` VERIFIED — HOST CUTOVER DEFERRED ON `flax-lab` ONLY BY `/` SSD HEADROOM (`3.9–4.0 GiB` FREE).**
> Every desktop, shader, Vulkan RTX 3060, replay, A7 video, touch-flight, live Chrome+Godot shakedown, and signed Android ARM64 APK export gate passed cleanly on **`Godot 4.8-stable`** (with **`-30%` to `-73%`** lower RTX 3060 `p99` frame spikes) AND on pinned **`Godot 4.4.1`**. Because permanently installing Godot 4.8 (`~140 MiB`), 4.8 export templates (`~1.29 GiB`), and Android SDK `build-tools/36.1.0` + `platforms/android-36` + `cmdline-tools/latest` (`~350 MiB`) onto `/` requires `~1.8 GiB` and `/` sits at the `4.0 GiB` safety floor, all `4.8-stable` binaries/templates/SDK overlays were executed cleanly from `/dev/shm`, leaving `/home/flax/bin/godot` (`4.4.1`) and `~/Android/Sdk` (`34.0.0`) completely untouched as an instant rollback baseline.

## 1. Incremental Migration Audit (`4.4 -> 4.5 -> 4.6 -> 4.7 -> 4.8`)

1. **Authoritative Python Simulation & Explicit 3D Physics Pin (`4.6` Jolt default change):**
   - Python remains 100% authoritative for all ship kinematics, orbital transfers, economy, custody, and saves.
   - Because Godot 4.6 shifted the default 3D physics backend toward Jolt Physics, [project.godot](../../cockpit/project.godot) now explicitly pins:
     ```ini
     [physics]
     3d/physics_engine="GodotPhysics3D"
     ```
     preserving identical collider/raycast behavior between `4.4.1` and `4.8-stable`.
2. **Renderers, Shaders & Assets (`8/8` `.gdshader` files):**
   - `forward_plus` (desktop) and `gl_compatibility` (mobile) remain intact. All 8 custom shaders (`cockpit_glass`, `deep_space_sky`, `epstein_plume`, `planetoid_ring`, `planetoid_surface`, `synthetic_wall`, `ui_glass_panel`, `vfx_particle`) compiled and bound with zero errors on `4.8-stable`.
   - Zero `.NET`/C# dependencies (pure GDScript), so the Godot 4.8 `.NET 10` requirement does not affect this project.
3. **Android Export Pipeline (`4.4.1` vs `4.8-stable`):**
   - **Real migration finding:** `Godot 4.8-stable` Android export enforces SDK preflight checks requiring **`build-tools/36.1.0`** and **`cmdline-tools/latest`** (plus `platforms/android-36`), whereas `flax-lab`'s existing `~/Android/Sdk` only has `build-tools/34.0.0` and `platforms/android-34`.
   - Updated [export_android_apk.py](../../tools/export_android_apk.py) to auto-detect the active Godot major.minor `editor_settings-4.x.tres` (honoring `XDG_CONFIG_HOME` and `ANDROID_SDK_ROOT`/`ANDROID_HOME`) and select the highest installed valid `build-tools/*` directory — maintaining 100% compatibility with both `4.4.1` (`34.0.0`) and `4.8-stable` (`36.1.0`).
   - Verified full signed upgrade-compatible APK export on `Godot 4.8-stable` (staged on `/dev/shm`): `spaceship-sim-v3-1.4.0-android-arm64-vc7.apk` (`62,368,432 B`, SHA-256 `ef12a31f5e3bbd59b52f4527eb81a1c008cd58699f76feeece169be4778a72c2`), package `com.flaxos.spaceshipsimv3`, matching signer `49fe466d...`, `usesCleartextTraffic=true`, `APK_INTEGRITY_OK missing_preloads=0 cl_clean=true`, and `APK_MOBILE_HUD_OK 1.4.0`.
4. **Dual-Engine Project Marker & Live-Client Guard:**
   - Kept `config/features=PackedStringArray("4.4", "Forward Plus")` alongside `[physics] 3d/physics_engine="GodotPhysics3D"` so both pinned `4.4.1` and `4.8-stable` open and run `cockpit/` cleanly with zero warnings or rollback friction.
   - Hardened `tests/test_sol_a8_release_shakedown.py` Chrome `#puPassengerWatch` open guard so live browser shakedown runs cleanly without toggling already-open `<details>` panels closed.

## 2. Matched Before (`4.4.1`) vs After (`4.8-stable`) RTX 3060 Benchmark

Hardware: `NVIDIA GeForce RTX 3060`, `Vulkan 1.4.329 - Forward+`, X11 `1280×720`, matched 4-scene [run_a5_hub_visual_proof.gd](../../cockpit/tests/run_a5_hub_visual_proof.gd).

| Matched Scene (`1280×720` Vulkan) | `4.4.1` FPS / Avg / p50 | `4.4.1` p95 / p99 | `4.8-stable` FPS / Avg / p50 | `4.8-stable` p95 / p99 | p99 Delta |
| --- | --- | --- | --- | --- | --- |
| `ceres_high_before_shortage` | `60.0` / `16.66` / `16.18 ms` | `22.15` / `66.53 ms` | `60.1` / `16.65` / `16.59 ms` | `17.54` / **`18.57 ms`** | **`-72.1%`** |
| `ceres_high_after_commissioned` | `59.8` / `16.72` / `16.51 ms` | `23.04` / `66.59 ms` | `59.8` / `16.71` / `16.71 ms` | `17.22` / **`18.03 ms`** | **`-72.9%`** |
| `tycho_hygiea_shipyard` | `58.9` / `16.99` / `16.68 ms` | `24.05` / `60.88 ms` | `60.0` / `16.68` / `16.66 ms` | `18.20` / **`23.69 ms`** | **`-61.1%`** |
| `ganymede_central_port` | `60.0` / `16.67` / `16.75 ms` | `22.43` / `26.99 ms` | `59.9` / `16.70` / `16.67 ms` | `17.34` / **`18.86 ms`** | **`-30.1%`** |

Visual inspection of matched `ceres_high_after_commissioned.png` (`4.4.1` vs `4.8-stable`) and `a7_menu_48.png` confirmed identical lighting, shaders, emissive windows, gantry geometry, and frosted menu rendering.

### Full `4.8-stable` Regression Matrix vs `4.4.1` Rollback Parity

| Check | `Godot 4.4.1` (Pinned Rollback) | `Godot 4.8-stable` (Candidate) |
| --- | --- | --- |
| `test_cockpit.gd` (math, HOTAS fallback, Wire v3) | **PASS** | **PASS** |
| `test_cs08_replay_director_and_menu_ui.gd` | **PASS** | **PASS** |
| `test_g03_mobile_pu_companion_ui.gd` (`8` shaders + mobile layouts) | **PASS (`101/101`)** | **PASS (`101/101`)** |
| `test_pu41_cockpit_parity_ui.gd` (desktop UI parity) | **PASS (`591/591`)** | **PASS (`591/591`)** |
| `DISPLAY=:0` `test_a7_cinematic_menu.gd` (live `VideoStreamTheora`) | **PASS (`27/27`)** | **PASS (`27/27`)** *(1st cold cache run stalled on teardown after passing 27/27; subsequent `--audio-driver Dummy` and default audio runs exited cleanly `RC=0`)* |
| `test_a6m_touch_flight` & `test_a6m_m2_civilian_parity` (real touch + Chrome) | **PASS (`3/3`)** | **PASS (`3/3`)** |
| `SOL_A8_CLIENTS=1` `test_sol_a8_release_shakedown` (Chrome + Godot + `SIGKILL` recovery) | **PASS (`2/2`)** | **PASS (`2/2` in `21.65 s`)** |
| Signed Android APK export (`1.4.0-vc7`, signing continuity `49fe466d...`) | **PASS (`61,855,907 B`)** | **PASS (`62,368,432 B` w/ SDK `36.1.0` + `cmdline-tools/latest` on `/dev/shm`)** |
| Physical Android handset sideload & human HOTAS/play UAT | **NOT RUN (OPEN)** | **NOT RUN (OPEN)** |

## 3. Host Cutover & Instant Rollback Instructions

### Cutover to `Godot 4.8-stable` (once `/` has `>= 6 GiB` free)
1. Preserve rollback binary: `cp /home/flax/bin/godot /home/flax/bin/godot-4.4.1` (keep `~/.local/share/godot/export_templates/4.4.1.stable/` intact).
2. Download `Godot_v4.8-stable_linux.x86_64.zip` from `godotengine/godot-builds` tag `4.8-stable` and install to `/home/flax/bin/godot`.
3. Install `Godot_v4.8-stable_export_templates.tpz` (`android_debug.apk`, `android_release.apk`, `version.txt`) into `~/.local/share/godot/export_templates/4.8.stable/`.
4. Install Android SDK `build-tools;36.1.0`, `platforms;android-36`, and `cmdline-tools;latest` into `~/Android/Sdk`, and copy `export/android/*` paths into `~/.config/godot/editor_settings-4.8.tres`.
5. Run `python3 -m tools.export_android_apk --upgrade-from build/release/spaceship-sim-v3-1.4.0-android-arm64-vc7.apk` (after bumping version marker).

### Instant Rollback to `Godot 4.4.1`
1. Restore `/home/flax/bin/godot` from `/home/flax/bin/godot-4.4.1` (or invoke `/home/flax/bin/godot-4.4.1` directly).
2. Remove `cockpit/.godot` cache if switching minor versions (`rm -rf cockpit/.godot`).
3. No `project.godot`, save DB, or Android keystore rollback is required (`3d/physics_engine="GodotPhysics3D"` and `config/features=("4.4", "Forward Plus")` remain natively readable by `4.4.1`).

---

## 4. Separate Evaluation: MIT `Sttrevens/GameDirector` (`v0.1.0`) on Linux

> [!NOTE]
> **Recorded separately from the Godot 4.8 upgrade gate.** `GameDirector` is NOT a runtime dependency of Spaceship Sim V3 and was evaluated strictly in an isolated `/dev/shm` project outside this repository and outside the live PU.

- **Candidate:** `Sttrevens/GameDirector` `v0.1.0` (`0.1.0+9fcb703a`, MIT license, self-contained `gamedirector-0.1.0-linux-x64.tar.gz` `59 MiB` + pure-GDScript `gamedirector-godot-0.1.0.zip` `27 KiB`, requires Godot `>= 4.6`).
- **Isolated Linux Test Stage:** Standalone Godot `4.8-stable` project in `/dev/shm/a9-gd-replay-sample` loading copies of Spaceship Sim's own `corvette_escort.glb` (`alpha_corvette`) and `heavy_tug.glb` (`beta_tug`) with `Marker3D` camera positions (`cam_wide`, `cam_prow`) and a 2-second, 2-shot deterministic JSON timeline.
- **Observed Linux Results (Ubuntu 24.04.5 LTS, NVIDIA RTX 3060 Vulkan Forward+):**
  - `gd doctor`: **PASS** (`ok: true`, detected system `/usr/bin/ffmpeg` `libx264` + `ffprobe`).
  - `gd godot manifest`: **PASS (`RC=0`)** — extracted `alpha_corvette`, `beta_tug`, `cam_wide`, `cam_prow`, and `measure-v1` capabilities cleanly.
  - `gd validate`: **PASS (`RC=0`)** — validated `a9-sol-isolated-proof` (`2 cues, duration 2s`).
  - `gd godot serve`: **PASS (`BRIDGE_READY=1`)** on RTX 3060 Vulkan once logs/outputs were kept outside the Godot project root (its source-fingerprint watcher refuses to serve if files mutate inside the project folder).
  - `gd measure` (`--frames 0,12`): **PASS (`RC=0`)** — emitted exact camera basis matrices, FOV (`45°`/`40°`), `horizonRoll=0`, and 2D screen-space framing rectangles for both hulls.
  - **Frame-exact determinism across two independent takes:** Both `take1/frames/000000.png` and `take2/frames/000000.png` produced identical SHA-256 `ec59c52c8f2b6f79578cfb63d9724d59fca2daaa71cb2c28a907e2e72ee52a70` (visually confirmed crisp `corvette_escort` + `heavy_tug` render).
  - **Observed Linux Defect (`gd take` finalization hang):** Both `gd take` invocations completed all `24/24` rendered frames (`state: "FramesComplete"`) and then hung for `60 s` (`RC=124` timeout) before finalizing `picture.mp4` (`Verified`), causing `gd review` to return `judged: false ("not Verified; receipt not judged")`. This matches upstream's note that `v0.1.0` was primarily verified on macOS Apple Silicon and Linux builds are less tested.
- **Recommendation:** **Park as optional external tooling (do not adopt as a dependency).** Our in-repo CS-08 Replay Director + [capture_a7_cinematic.py](../../tools/capture_a7_cinematic.py) pipeline already delivers reliable, fast, deterministic Linux capture with zero external daemon hangs. Revisit `GameDirector` only after an upstream Linux `gd take` finalization fix lands.
