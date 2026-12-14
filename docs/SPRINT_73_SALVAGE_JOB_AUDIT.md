# Sprint 73 — Salvage as One Complete Job (Live Coverage Audit & Scope)

## 1. Live Coverage Audit (Pre-Sprint 73 Baseline)

Before adding code, every salvage and custody path in `~/games/spaceship-sim-v3` (HEAD `fe660d6`, preserving all 23 pre-existing Astra working-tree entries untouched) was audited against the Sprint 73 goal:

> *"Accept a job, recover and tow the cargo, return it to the right berth, get a readable receipt and see a lasting result."*

Two parallel salvage implementations exist in the repository:
1. **Scripted tactical-watch drills (`dead_weight_01`, `finders_keepers_01`, `after_silence_01`)** in Astra's `flight_lab/operations/recovery.py` (tested by `tests/test_tactical_recovery.py`): card-driven industrial watch drills where the tug spawns 16 m from `freight_08` and 10 m from `south_berth`. **Preserved completely untouched.**
2. **Free-flight Newtonian sector salvage (`SectorController` + `TetherController` + `ShipActor.deliver_salvage`)** in `flight_lab/sector.py`, `flight_lab/tether.py`, and `flight_lab/fleet.py` (tested by `tests/test_s68_live_ordnance_gimbal_and_salvage.py`): real 3D Newtonian flight, grapple envelope, momentum-conserving spring tow, multi-berth wrong-berth rejection, receipt generation, and checkpoint save/reload.

### Step-by-Step Coverage Matrix (Free-Flight Sector Salvage)

| Job Step | Pre-Sprint 73 Status | Live Codebase Evidence & Gaps | Sprint 73 Action |
|---|---|---|---|
| **Single authored salvage job** | **Missing** | Only combat-mixed `sector_01` (40 km) and `sector_sandbox_v2` (24 km) had `haul_salvage` contracts; no compact single-job manifest with clear customer, cargo manifest, payout, and wrong-berth diversion. | Author `flight_lab/scenarios/manifests/salvage_job_01.json` (`heavy_tug`, `freight_pod_08`, wrong berth `ceres_north_collar`, booked berth `tycho_south_collar`, `650 cr` contract) + `--salvage-job` one-command launcher. |
| **Job framing & milestone status** | **Missing** | Native HUD only printed `CONTRACT: <id>` in a tiny motion-card footer; Ops had an unlabeled `CON>` button; Web `/helm` had no salvage milestone/grapple controls. | Add distinct **Accept → Attach → Haul → Deliver → Receipt** milestone UI in Native HUD (`instruments.gd`), Native Ops (`ops_panel.gd`), Web `/helm`, and Web `/ops`. |
| **Industrial grapple & winch** | **Proven (sim); Gap (Helm UX)** | `TetherController` (`try_attach` `<= 22 m`, `<= 0.55 m/s`, momentum conservation, `reel`/`hold`/`payout`, tension snap) proven in `test_tether.py` & `test_s68`; Native `[T]` and Engineering winch controls exist, but Helm did not show grapple readiness/envelope and Web `/helm` lacked attach/detach. | Surface grapple envelope & `[T]` cue on Native HUD and add Attach/Detach Grapple, Winch/Status, and Deliver controls on Web `/helm` (keeping `tether_max_n` configurable per tug manifest so `salvage_job_01` uses `900 N` without altering legacy `450 N` tests). |
| **Allowed berth & wrong-berth recovery** | **Proven (sim); Implemented but unproven (UI)** | `SectorController.evaluate_contracts` & `ShipActor.deliver_salvage` reject wrong berths (`wrong_receiving_berth`), preserve custody on ship, and keep `credits == 0`; however, no structured `salvage_rejection` snapshot state existed for persistent HUD/web guidance banners. | Emit conditional `salvage_rejection` snapshot field (0 extra idle wire bytes on `sector_sandbox_v2`), persist in checkpoints, and display a high-contrast recoverable wrong-berth banner telling the crew custody remains on ship and where to divert. |
| **Custody & readable receipt** | **Implemented but incomplete** | `last_salvage_receipt` only recorded `{id, contract_id, target_id, berth_id, custodian, peak_load_n, tick}` — omitting `reward_credits`, `cargo_label`, `customer`, and delivered cargo state. | Enrich `last_salvage_receipt` with `reward_credits`, `cargo_label`, `customer`, `credited`; stamp delivered cargo with `custodian` & `delivered`; render a readable Receipt + Credits card in Native & Web stations. |
| **Cold save/reload & no duplicate receipt** | **Implemented in sim; Unproven end-to-end on disk** | `export_state`/`restore_state` and `sector_save` (`F9`) / `Simulation.from_checkpoint` exist, but no test proved mid-tow + post-delivery cold JSON reload on disk with preserved custody/credits/receipt and denied re-accept / re-delivery. | Harden `accept_contract` & `restore_state` against duplicate completion/payout, auto-create `--sector-save` parent dirs, and prove cold disk save/reload in `tests/test_s73_salvage_job.py` and `tools/salvage_job_proof.py`. |

## 2. Scope Guardrails (Runway §73)

- **One job, one tug, one route, one cargo piece, one payout (`650 cr`).**
- **No** new salvage tiers, gear families, economy overhaul, or campaign expansion.
- **Zero** idle wire-budget regression on `sector_sandbox_v2` (`<= 15,000 B` strict).
- **Zero** edits to Astra's 23 pre-existing dirty files (`flight_lab/operations/*`, `flight_lab/simulation.py`, `flight_lab/server.py`, `cockpit/helm.gd`, `cockpit/tactical_panel.gd`, `cockpit/tests/test_cockpit.gd`, etc.).

## 3. Sprint 73 Exit Gate Verification Summary

| Exit Gate Requirement | Status | Proof |
|---|---|---|
| Positive run from job start through readable receipt & lasting credits | **PROVEN (Automated + Live Flight)** | `test_s73_salvage_job.py` + live 3D Newtonian run in `tools/salvage_job_proof.py`: `RCV-salvage_ice_core_01`, `+650 cr`, peak `850.9 N / 900 N`, custodian `tycho_south_collar`. |
| Recoverable wrong-berth refusal preserving custody & contract | **PROVEN (Automated + Live Flight + Visually Inspected)** | Approaching/delivering at `ceres_north_collar` emits `wrong_receiving_berth` + `salvage_rejection`, keeps tether `ATTACHED` and `credits == 0`, displays crimson recovery banner on Native HUD & Web `/helm` & `/ops`, then recovers cleanly to `tycho_south_collar`. |
| Cold disk save/reload preserving custody/credits/receipt with zero duplicate payout | **PROVEN (Automated + Live Server Restart)** | `sector_save` (`F9`) writes JSON checkpoint to disk; cold `Simulation.from_checkpoint` & fresh `flight_lab.server --load-save` preserve mid-tow tether & post-delivery receipt/credits (`650 cr`) and deny duplicate accept (`contract_already_completed`) and duplicate deliver (`no_active_salvage_contract`). |
| Wire budget (`<= 15,000 B`) | **PROVEN** | `salvage_job_01`: `10,557 B`; `sector_sandbox_v2`: `14,135 B`. |
| Human playtest & physical Dual-VKB HOTAS | **OPEN (Not Run)** | Run `python3 -m flight_lab.launch --salvage-job` for the 5-minute human shakedown. |

