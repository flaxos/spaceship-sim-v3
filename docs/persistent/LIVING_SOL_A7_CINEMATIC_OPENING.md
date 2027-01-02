# Living Sol A7 · Gameplay-Derived Cinematic Opening (`IRON IN THE DUST`)

Baseline: `main` @ `85b7230` (PR #174 merged, A6 Career Depth & Balance).  
Roadmap reference: [A7 — Cinematic title sequence](LIVING_SOL_ADVENTURES_ROADMAP.md#a7--cinematic-title-sequence-a-ship-with-a-story).

## 1. Authoritative Provenance & Non-Negotiables

- **100% gameplay-derived footage:** Captured from an isolated, deterministic CS-08 Proving Grounds replay (`aegis_cruiser_flagship_2v2`, `seed=707`, `1,800` ticks: `aegis_cruiser` + `corvette_escort` vs `halberd_destroyer` + `umbra_stealth`, recording `142` railgun shots, `4` torpedo launches, and `4` countermeasure spoofs) rendered through the existing Godot `4.4.1` Vulkan Forward+ `FlightView` and `ReplayTheatre` (`REPLAY_DIRECTOR`) with presentation-only HUD suppression (`instruments.visible = false`) and a presentation-only ringed planetoid backdrop (`backdrop_planetoid`). Zero live persistent-universe state or saves are touched.
- **Reproducible multi-manifest proof (12 s, 3 shots):** Before capturing the 36 s master, [capture_a7_cinematic.py](../../tools/capture_a7_cinematic.py) renders the exact same isolated replay under two distinct camera manifests (`proof_3shot_manifest` and `proof_3shot_alt_manifest`) and asserts that `replay_sha256` (`f6ed312a0b1adbfa5a68364436d1e496085f78fe63e97bed2dbcec0b1e8fc0b9`) is bit-for-bit unchanged while frame 0 renders genuinely different angles (`26e76db5ba... != b3cef567f2...`).
- **Original media & fonts only:** All sound stems (`epstein_hum.wav`, `suit_breath.wav`, `torp_launch.wav`, `railgun_thump.wav`, `pdc_burst.wav`, `hull_impact.wav` — including a vacuum hush across Shot 5 `25.2–29.6 s`) and title typography (`Quicksand-Bold.ttf`, `NotoSansMono-Regular.ttf`) come strictly from in-repo original assets. No borrowed TV footage, music, or logos.
- **Bounded distribution assets & scratch storage:** All raw scratch replay logs and JPEG frames are staged in `/dev/shm/ssv3-a7-build` and deleted automatically after encoding. Only the bounded final assets and three 960×540 provenance PNGs are tracked in Git.

## 2. Shipped Assets & Shot List

- Shot list & camera manifests: [shot_list.json](a7_cinematic/shot_list.json)
- Exact capture manifest & SHA-256 provenance: [provenance.json](a7_cinematic/provenance.json)
- Native Godot video clip: [a7_opening_sequence.ogv](../../cockpit/assets/cinematics/a7_opening_sequence.ogv) (`5,837,230 B` / `5.57 MiB`, `36.0 s`, `1280×720`, `30 fps`, Ogg Theora + `44.1 kHz` Vorbis stereo, SHA-256 `caed23c15ec9b6f01100681ac70f95c4f1ab2ff6e65c71bbb742abc26e98ff1b`)
- Reduced-motion / mobile / low-resource poster fallback: [a7_opening_poster.png](../../cockpit/assets/cinematics/a7_opening_poster.png) (`248,555 B` / `243 KiB`, `960×540`)
- Three provenance stills:
  - Shot 1 (`0–6 s` · Planetoid limb & `aegis_cruiser` silhouette): [shot_01_planet_limb.png](a7_cinematic/shot_01_planet_limb.png)
  - Shot 3 (`12–19 s` · Torpedo & PDC volley over ringed limb): [shot_03_torpedo_volley.png](a7_cinematic/shot_03_torpedo_volley.png)
  - Shot 6 (`30–36 s` · Horizon pull-out & original `"IRON IN THE DUST"` reveal): [shot_06_title_horizon.png](a7_cinematic/shot_06_title_horizon.png)

| Beat | Window | Subject & Camera Language |
| --- | --- | --- |
| `shot_01_planet_limb` | `0.0–6.0 s` | Slow orbital reveal across ringed planetoid limb onto sunlit `aegis_cruiser` (`alpha_lead`) with emerging Epstein drive glow. |
| `shot_02_hull_flyby` | `6.0–12.0 s` | Tight sweep past `corvette_escort` (`alpha_wing`) plating and RCS ports pulling back into wide formation scale. |
| `shot_03_torpedo_volley` | `12.0–19.0 s` | `aegis_cruiser` salvo launch, bow PDC fire, and distant railgun flashes over the sunlit ring plane. |
| `shot_04_countermeasures` | `19.0–25.0 s` | Opposing `halberd_destroyer` (`beta_lead`) deploying thermal countermeasures and defensive fire. |
| `shot_05_drifting_hulk` | `25.0–30.0 s` | High-contrast silent vacuum study (`25.2–29.6 s` audio hush) drifting across scarred plating. |
| `shot_06_title_horizon` | `30.0–36.0 s` | Pull-out past the cruising flagship against deep Sol starfield with high-contrast `"IRON IN THE DUST"` / `"LIVING SOL · HARD-ORBIT BRIDGE SIMULATION"` title bar. |

## 3. Main Menu Integration, Accessibility & Lifecycle

Implemented in [main_menu.gd](../../cockpit/menu/main_menu.gd) and [settings_panel.gd](../../cockpit/menu/settings_panel.gd):

- **Non-blocking menu:** `A7IntroAttractLayer` sits behind the existing `MainMenu` (`MOUSE_FILTER_IGNORE` on all layers). Campaign, Living Sandbox, Training & Combat, Persistent Universe, Multiplayer, Drydock, Creation Suite, HOTAS, Settings, Replay, and `LAUNCH SORTIE` remain immediately clickable on frame 1; startup never auto-connects to or mutates any persistent universe.
- **Direct controls & persisted accessibility settings:** Dedicated controls in the menu (`SKIP INTRO` / `PLAY INTRO`, `MUTE INTRO`, `REDUCED MOTION`, `REDUCED FLASH`) plus persisted entries in Settings (`intro_autoplay`, `intro_muted`, `reduced_motion`, `reduced_flash`).
- **Mobile & low-resource fallback:** Android/iOS, mobile-UI, GL Compatibility, headless, and `reduced_motion` modes automatically skip video decoding and show the crisp `a7_opening_poster.png` fallback while freezing animated 3D backdrop motion when `reduced_motion` is enabled.
- **Clean resource lifecycle:** Skipping, launching a sortie, hiding the menu, or exiting frees `VideoStreamPlayer.stream` cleanly; reopening restarts cleanly across repeated open/close cycles without stale decoders or lingering audio.

## 4. Reproduce Command

```bash
DISPLAY=:0 python3 -m tools.capture_a7_cinematic --resolution 1280x720
```

## 5. Verification Summary

- **Automated & headless (`unittest` + CI):** `python3 -m unittest tests.test_sol_a7_cinematic tests.test_h01_ci_workflow -v` verifies `shot_list.json`, `provenance.json` SHA-256 matches, 12 s multi-manifest replay immutability, bounded asset budgets, all 3 provenance stills, and headless Godot `test_a7_cinematic_menu.gd` (`27/27` checks).
- **Live native PC GPU playback (NVIDIA RTX 3060, Vulkan 1.4.329 Forward+):** `DISPLAY=:0 godot --path cockpit --resolution 1280x720 --script res://tests/test_a7_cinematic_menu.gd` (`27/27` checks, `0` fails) proved real `VideoStreamTheora` live playback, immediate tab/launch responsiveness during playback, mute/reduced-flash/reduced-motion/skip controls, 3 consecutive hide/reopen resource-release cycles, and desktop (`1280×720`) + phone-landscape (`844×390`) layout fit.
- **Visual inspection:** Inspected live Vulkan menu render, `a7_opening_poster.png`, all three provenance PNGs, and decoded frames from the final `5.57 MiB` `a7_opening_sequence.ogv`.
- **Open gates (not claimed from desktop):** Physical Android handset poster/menu visual check and human aesthetic sign-off remain explicitly open.
