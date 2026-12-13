# Sprint 68 — Live 3D Flight & Sandbox Integration of Phase 14–15 Systems (`ADR-072`)

**Phase:** 16 (Live 3D Flight, Drydock 3.0 & Living Belt Sandbox Unification)

**Contract:** [DECISIONS.md](DECISIONS.md) `ADR-072` · Bridges Phases 14–15 ([Sprints 59–66](TACTICAL_OPERATIONS_MASTER_DESIGN.md)) directly into live 3D Newtonian flight, `DrydockHangar` outfitting, `sector_sandbox_v2`, and the Godot + Web Cockpit stations.

**Status:** Implemented & clean-commit verified on `3f93dd0`; Human UAT, Physical Hardware & Astra review pending

---

## 1. Goal & Scope

Phases 14 and 15 introduced Drydock 3.0 equipment families/variants/rail mounts (`Rocket` / `Missile` / `Torpedo`, `Unguided` / `Guided` / `Smart`, `Fixed` vs `Tracking-gimbal`) and industrial grapple/winch/collar salvage custody across the 16 Tactical Operations fixtures (`flight_lab/operations/`).

Sprint 68 brings those capabilities directly into **live 3D spaceflight, Drydock 3.0 hull outfitting, and the endless Living Belt Sandbox (`sector_sandbox_v2`)** under the single Python simulation authority (`AGENTS.md`):

1. **Drydock 3.0 Physical Loadout Presets (`flight_lab/hulls/loadouts.py`, `flight_lab/operations/yard.py`, `cockpit/menu/drydock_hangar.gd`):**
   - Preserve all 6 existing presets (`standard`, `long_haul`, `stealth_recon`, `pdc_screen`, `heavy_ordnance`, `salvage_rig`) with zero behavioral regression.
   - Add 4 hardpoint-validated presets selectable from `MainMenu` -> `Drydock 3.0`, `--loadout`, docked `service` `"loadout"`, and `migrate_preset`:
     - `rocket_pod` (*Unguided 70mm Salvo Rocket Pod*, requires `pd_turrets >= 1`, `+95 kg`, `16` rounds): eligible on `kestrel_recon`, `lab_courier`, `corvette_escort`, `morrigan_patrol`, and `bastion_gunship`; rejected on `heavy_tug` (`pd_turrets == 0`).
     - `guided_missile_rack` (*Guided Interceptor Missile Rack*, requires `torpedo_tubes >= 1`, `+130 kg`, `10` missiles): agile `90 m/s²` interceptors; rejected on `heavy_tug` (`torpedo_tubes == 0`).
     - `smart_torp_bay` (*Smart Retargeting Torpedo Bay*, requires `torpedo_tubes >= 1`, `+165 kg`, `+4` smart torpedoes): flare-resistant seeker with autonomous mid-flight retargeting.
     - `gimbal_rail` (*12° Tracking-Gimbal Twin-Rail Mount*, requires `railguns >= 2`, `+190 kg`, `+8` rail rounds, `weapon_mount: "TRACKING_GIMBAL"`, `weapon_gimbal_deg: 12.0`): **exclusive to `bastion_gunship`** (`railguns == 2`, matching [Sprint 62](SPRINT_62_RAIL_MOUNTS.md) `FL-B-02`); cleanly refused on single-rail and unarmed hulls.
   - Sync `DrydockHangar` hardpoint specs with the authoritative JSON manifests and visualize the `±12°` gimbal cone on `_ArcSchematic`.

2. **Physical Rockets, Guided Missiles, Smart Torpedoes & `12°` Tracking-Gimbal Railgun in 3D Flight (`flight_lab/systems.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`, `flight_lab/shipos.py`):**
   - **Tracking-Gimbal Railgun (`TRACKING_GIMBAL`, `12.0°`):** Baseline hulls (`standard` loadout) remain `FIXED_FORWARD` (`0.0°`, `ADR-011`). When `bastion_gunship` fits `gimbal_rail`, `fire_forward_railgun` solves the `6,000 m/s` ballistic lead vector (relative velocity + local gravity feedforward) to the active locked/boresight hostile track; if within `12.0°` of hull `+X` nose, the slug launches along the exact gimbaled lead vector with momentum-conserving recoil along `-shot_dir` (`railgun_fired` `extra.gimbal_deg`). Outside `12.0°` or without lock, shots fire along `0.0°` hull `+X`.
   - **Unguided Rockets (`rocket_pod`):** Dumb-fire `850 m/s` forward impulse + ship velocity (`ops` `"launch_ordnance"`, ShipOS `rocket` / `ordnance`), requiring **no sensor lock** (fires even with `sensors` offline/jammed), immune to decoy CM flare spoofing, integrated by Velocity-Verlet gravity, interceptable by 40mm PDCs (`damage: 0.34`, `48 m` proximity/impact, `18`-tick cycle).
   - **Guided Missiles (`guided_missile_rack`):** Fast `28`-tick cycle, `90 m/s²` proportional guidance up to `850 m/s` closing speed (`damage: 0.42`, `ttl: 540`), requiring an active sensor track and counterable by decoy CM flares (`420 m`) and PDCs.
   - **Smart Torpedoes (`smart_torp_bay`):** Flare-resistant seeker (`110 m` CM spoof gate vs `420 m` standard, `80 m/s²` thrust) that autonomously retargets onto the nearest unoccluded hostile contact/ship within `3,500 m` if its primary target is destroyed or neutralized mid-flight (`"smart_ordnance_retargeted"` event).
   - Refill `ordnance_ammo` alongside rail/torpedo/CM magazines during docked `"rearm"` service and persist across continuous checkpoints (`export_state` / `restore_state`) and `flight_lab.replay`.

3. **Winch Drum Spooling & Grapple-to-Berth Salvage Custody in `sector_sandbox_v2` (`flight_lab/tether.py`, `flight_lab/wire.py`, `flight_lab/sector.py`, `flight_lab/sandbox.py`, `flight_lab/simulation.py`):**
   - Extend Wire `"tether"` and ShipOS `tether` with `"reel"` (`-0.50 m/s` down to `6.0 m`), `"payout"` (`+0.50 m/s` up to `35.0 m`), and `"hold"` on winch-equipped hulls (`tether_winch >= 1`: `heavy_tug`, `lab_courier`, `bastion_gunship`), tracking `peak_tension_n` across the tow while conserving linear momentum across ship and cargo.
   - Enforce explicit **depot receiving collar custody & wrong-berth rejection** on `haul_salvage` and `gravity_salvage` contracts:
     - Towing contract salvage into a **non-booked** berth collar (`<= 120 m` & `<= 1.5 m/s` relative speed, or `HARD_LATCH` docked at another berth while towing, or explicit `ops` `"deliver_salvage"` / ShipOS `deliver` at the wrong berth) rejects transfer with `wrong_receiving_berth`, keeping custody on `ship.ship_id` and posting a shared ship `WARNING` alert + `"salvage_transfer_rejected"` event naming both the active custodian (`ship.ship_id`) and the booked receiving berth (`dest_berth`).
     - Delivering the salvage target into the **booked** `dest_berth` collar (`<= 120 m` & `<= 1.5 m/s` relative speed, or `<= 250 m` while `HARD_LATCH` docked with tether `ATTACHED`) safely detaches the tether, damps cargo velocity to the berth frame, issues one idempotent custody receipt (`"cargo_received"` event + `salvage_receipt` recording `custodian: dest_berth`, `target_id`, `berth_id`, `peak_load_n`, `tick`), pays out contract credits & faction reputation once, and in `LivingBeltSandbox` clears the delivered cargo contact and spawns a fresh deterministic drifting salvage wreck for subsequent contracts.

4. **Godot Cockpit, 3D VFX & Web Cockpit Controls (`cockpit/`, `web_cockpit/`):**
   - `OpsPanel`, `EngineeringPanel`, `Instruments`, `FlightView`, `Helm`, and Web Cockpit `/ops` + `/engineering` (zero `.innerHTML`/`.outerHTML`) expose `TRACKING_GIMBAL` (`±12°`) vs `FIXED_FORWARD` (`0°`) fire-control state, rocket/missile/smart ordnance launch & ammo badges, distinct 3D rocket streak VFX, winch `REEL` / `HOLD` / `PAYOUT` controls, and live salvage custody / receipt readouts.

5. **Wire Budget Invariant (`<= 15,000 B` on `sector_sandbox_v2`):**
   - Optional ordnance, spooling, and salvage-receipt snapshot fields are emitted only when active/non-default, adding **`0 bytes`** to baseline `sector_sandbox_v2` snapshots (`14,968 B <= 15,000 B`).

---

## 2. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Hardpoint & Mount Gating | `gimbal_rail` installs only on `bastion_gunship` (`railguns >= 2`); `rocket_pod` requires `pd_turrets >= 1`; `guided_missile_rack` & `smart_torp_bay` require `torpedo_tubes >= 1`; `heavy_tug` rejects weapon pods cleanly without mutating ship truth. `migrate_preset` agrees across all 6 hulls × 10 presets. |
| Physical Weapons & `12°` Gimbal | `bastion_gunship` + `gimbal_rail` hits an off-boresight target (`<= 12°`) with momentum-conserving recoil along `-shot_dir` while missing `> 12°` off-nose and leaving `standard` loadouts strictly `0°` `FIXED_FORWARD`. Rockets fire blind without sensor lock and ignore CM flares; guided missiles track at `90 m/s²` and spoof on flares; smart torpedoes resist distant flares and retarget mid-flight (`smart_ordnance_retargeted`). |
| Live Sandbox Grapple-to-Berth Custody | On `sector_sandbox_v2` (`heavy_tug`), crew accepts `gravity_salvage`, attaches tether, spools winch (`reel` -> `hold`), triggers `wrong_receiving_berth` rejection alert at a non-booked depot preserving `ship_id` custody, delivers into booked receiving collar (`cargo_received`, single payout + `+rep`), spawns fresh sandbox wreck, and round-trips continuous `F9` checkpoint + `flight_lab.replay` bit-identically. |
| Wire, UI, Browser & GPU Regression | `sector_sandbox_v2` baseline Wire `v=2` frame stays `<= 15,000 B`; `0` unsafe DOM sinks in `web_cockpit/`; full `make flight-test`, `test_cockpit.gd`, `make tactical-smoke`, Chrome `make tactical-browser-smoke`, `make web-smoke`, all 7 native Godot smoke suites, and RTX 3060 `HIGH`/`ULTRA` soak benchmarks pass on the clean commit SHA. |
