# Sprint 34 · Front-End UX, Drydock Hangar, HOTAS Wizard & 3D Replay Theatre (`ADR-038`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-038`; unifies launching, Campaign Star Map, Squadron Lobby, 3D Drydock Outfitting, Keybind/Dual-VKB Visual Wizard, Accessibility Settings, and a 3D Mission Replay Theatre inside Godot without CLI flags).**

## 1. Outcome & Scope
Make *Spaceship Sim V3* effortless to pick up and joyously tactile from double-click launch through post-action review:

- **Zero-CLI Game Front-End (`cockpit/menu/`):**
  1. **Main Title & Mission Modes:** *Continue / New Campaign ("Iron in the Dust")*, *Living Belt Sandbox*, *Instant Skirmish Builder*, *Multiplayer Squadron Browser / Host*, and *Training Drills*.
  2. **In-Game Drydock Outfitting Hangar:** Inspect 3D `.glb` hull turntable, visualize PDC turret fire arcs & compartment deck layout, customize torpedo/rail/fuel/EW pods before launch.
  3. **Visual Keybind & Dual-VKB Calibration Wizard:** Graphical Dual-VKB stick/omni-throttle schematic showing live axes, deadzones, curve previews, swap-roles helper, and full keyboard/HOTAS rebinding.
  4. **Accessibility & QoL Suite:** Graphics tier (`Vulkan Forward+` vs `Compat`), independent audio bus sliders, camera mouse-freelook sensitivity, colorblind HUD palettes (*Default*, *High-Contrast*, *Tritanopia*), UI font scaling (`1080p`/`1440p`/`4K`), and contextual tutorial overlay cards.
- **3D Tactical Replay Theatre (`cockpit/replay_theatre.gd`):**
  - Loads deterministic `flight_lab.replay` recordings into the live 3D engine with timeline scrub, speed (`0.25x–8x`), camera hop across every ship & torpedo, and **`TRUE` vs `FOG-OF-WAR`** vision toggle!

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| End-to-end UI flow & replay theatre check | Automated UI smoke launches Title -> Drydock -> Mission -> Exit cleanly without leaked host subprocesses, then loads and scrubs saved `replay` cleanly (`0` `SCRIPT ERROR`s). |
| Multi-resolution Vulkan visual check | Captures at `1280×760` and `1920×1080` verify legible menus, crisp Drydock turntable, and readable accessible palettes. |
