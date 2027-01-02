# Spaceship Sim V3 — Lore & Player Copy Guide (`ShipOS-STE-300 v1.0.0`)

**Status:** Active Standard (`A10.1` · supersedes `UAT-03` / `ADR-151` prose rules while preserving existing lint gates)  
**Scope:** Web Cockpit (`/universe`, legacy bridge pages, `/term`, `/creator`, `/studio`), Native Godot Client (`cockpit/`), Android Companion (`cockpit/mobile_pu_hud.gd`), ShipOS Terminal (`flight_lab/universe/pu_shipos.py`), and Tutorials/Campaigns.  
**Normative Sources:**
- [`data/copy/ste300_bank.json`](../data/copy/ste300_bank.json) (`1,680` approved operational English terms)
- [`data/copy/ste300_living_sol_additions.json`](../data/copy/ste300_living_sol_additions.json) (`16` Living Sol A6–A9 domain extensions)
- [`data/copy/ste300_story_proposals.json`](../data/copy/ste300_story_proposals.json) (`12` story-only proposals, `proposal-only`)
- [`data/copy/ste300_exceptions.json`](../data/copy/ste300_exceptions.json) (dated technical/protocol exceptions)
- [`data/copy/ste300_migration_map.json`](../data/copy/ste300_migration_map.json) (Ceres pilot & franchise display migrations)
- Excel human-review dictionary generator: `python3 -m tools.export_ste300_xlsx --out build/ste300_review_workbook.xlsx`

**Enforced by:** `python3 -m tools.lint_lore_copy` (`make copy-lint`), `python3 -m tools.ste300_check`, `tests/test_uat03_lore_copy_lint.py`, and `tests/test_a10_ste300_vocabulary.py`.

---

## 1. The Dual-Layer Bridge Standard

Every screen in Spaceship Sim V3 serves two legitimate audiences without dumbing down the simulation:

1. **Primary / Simple Layer (default on launch)** — Concise, sentence-case `ShipOS-STE-300` operational English. Within **2 seconds**, a player must see **(a) ship and location, (b) current state, and (c) the next action**. Raw internal frame IDs (`BCI:*`, `SOL_ICRF`), snake_case entity IDs (`hesper_01`), schema tokens, and ALL-CAPS control walls do **not** appear here.
2. **Advanced / ShipOS Layer (opt-in toggle)** — Exposes full flight-engineering and astrodynamics telemetry (`BCI:ceres`, `SOL_ICRF`, `ALT`, `Δv`, `GMB`, `[ACTUAL]` vs `[EST.]`) backed by plain-English labels and tooltips.

---

## 2. STE-300 Operational Rules & Semantic Contracts

- **Sentence case & crisp SI units:** Write `Approve flight plan`, `Calculate route`, `Cut thrust`, `Connection settings`, `Sol navigation`. Always keep exact SI unit casing with a nonbreaking space (`450 kg`, `132.4 km/s`, `2 h 05 min`, `2,200 Cr`, `98.2 kPa`, `295 K` — never `KG`, `CR`, `KM/S`, `450kg`, `12 °`).
- **Approval ≠ Execution:** Separate local selection (`Route selected`), pending network dispatch (`Approval pending`), HTTP 200 confirmation (`Flight plan approved`), and confirmed telemetry motion (`Underway`). Never claim `"ship departing"` on approval alone.
- **Unavailable ≠ Disabled:** Omit capabilities absent from the current hull (or label `Not available on this hull`). Temporarily blocked actions explain the exact requirement and permitted next step (`Cargo hold full. Review cargo.`, `Only the captain can answer.`, `View only. Only authorized crew can claim Helm.`).
- **Docked ≠ Arriving ≠ Drive Cut Lock:** Use `Arriving` for approach corridors, `Docked at {port}` only after confirmed berth hard latch, and `Drive cut locked. Return controls to neutral. Re-arm Helm.` for drive cut inhibition. Never reuse `HARD_LATCH` as a generic label.
- **Estimate ≠ Settled Pay:** Mark projections `[EST.]` (`Estimated fuel use: 36 kg [EST.]`, `Contract active · 2,200 Cr in escrow`) and confirm payment only after a real server receipt (`Cargo delivered · 2,200 Cr received`). Never label gross payout minus refuel debit as net profit.
- **Narrative vs Operational Separation:** Character hails, crew remarks, and port bulletins retain distinct original voice (*"The galley's down to the last kettle."*), always paired with a separate STE-300 operational line stating exact cargo mass, deadline, cost, or consequence.
- **Immutable Wire & Save IDs:** Never rename SQLite keys, protocol fields, scenario IDs, or catalog identifiers (`epstein_torch`, `tycho_union`, `rocinante`, `stim_load`) to change display copy.

---

## 3. Canonical Replacement Table

| Raw / Legacy Display Token | Primary / Simple Layer Copy (STE-300) | Advanced / ShipOS / Wire Notes |
| --- | --- | --- |
| `BCI:ceres` (and any `BCI:<body_id>`) | `Ceres Local Orbit` (`<Body> Local Orbit`) | `Ceres Orbit (BCI:ceres)` in Advanced view only (`EXC-001`). |
| `SOL_ICRF` | `Deep Sol Transit` | `Sol Inertial (SOL_ICRF)` in Advanced view only (`EXC-002`). |
| `APPROVE AUTONOMOUS PLAN` | `Approve flight plan` | Adjacent disclosure when replacing an active plan or enabling offline continuation. |
| `COMPUTE TRANSFER PLANS` / `RECOMPUTE` | `Calculate route` / `Recalculate route` | Candidate routes carry explicit `[EST.]` badges. |
| `HARD CUT` (bridge / Android) | `Cut thrust` | Immediate execution (zero confirm modal); status: `Drive cut locked`. |
| `HARD CUT / TAKE HELM` (`#puCutBtn`) | `Pause flight plan` (separate from `Cut thrust` and `Claim Helm`) | Never imply Helm takeover from plan `cut`/`hold`. |
| `ACCOUNT & RECONNECT…` / `SYNC TOKEN` | `Connection settings` | Inside modal: `Save access token`, `Redeem invite code`, `Reconnect`, `Sign out`. |
| `Epstein Torch` / `Epstein Drive` | `Longburn drive` (`S3-ENGINEERING-200`) | Persistent wire/loadout ID `epstein_torch` stays unchanged (`EXC-006`). |
| `Juice` / `JCE` | `Acceleration aid` (`S3-CREW-105`) | Persistent wire key `stim_load` stays unchanged; show exact doses & max `g`. |
| `Tycho Station` / `Tycho Union` | `Wick Yard` / `Belt Yard Union` (`S3-FICTION-009`, `S3-COMPANY-054`) | Persistent IDs `tycho_union`, `tycho_dock`, `hygiea_shipyard` stay unchanged; astronomical `Hygiea` stays. |
| `Rocinante` / `MCRN` / `UNN` / `Belter` | `UCS Meridian` / `Coalition Navy` / `Belt veteran` | Display-only original faction & role names; scenario key `rocinante` stays immutable. |
| `km/s dv` | `Reach: 12.4 km/s (18.0 km/s full tank)` | `Δv` permitted in Advanced telemetry & tooltips. |
| `TTI` / `BORE` / `VREL` / `CLS` | `Impact in 14.2 s` / `Aim error` / `Relative speed` / `Closing` | Compact abbreviations permitted only in Advanced HUD / ShipOS. |
| `PDC BLIND·ROLL` | `PDC blind arc · Roll` | Actionable instruction: roll the hull. |
| `SYS NOMINAL · ATMO OK` | `Systems nominal · Air OK` | Plain English without shorthand wall. |
| `INTRA_SOI` | `Local transfer` | Humanized via `_humanize_token()` / `prettyToken()`. |
| `HARD_LATCH` | `Drive cut locked` (drive) / `Docked at {port}` (berth) | Strictly disambiguated by context. |
| `MOONS: ALL (+PROV)` | `Moons: All (+EST.)` | Never expose `+PROV` in dropdown labels. |

---

## 4. Banned Phrases (Enforced by `make copy-lint` and `tools.ste300_check`)

Player-facing operational UI files must never contain:

- **Developer / internal spec leaks:** `omniscient god-view`, `overlay registry`, `dag linter audit`, `conservation laws satisfied`, `proving telemetry`, `stock-vs-modified diff`
- **Generic AI-slop filler:** `delve into`, `seamless experience`, `cutting-edge`, `game-changer`, `synergy`, `leverage the`, `unlock the power`
- **Replaced shorthand leaks on primary strips:** `SYS NOMINAL · ATMO OK`, `PDC BLIND·ROLL`, `MOONS: ALL (+PROV)`
- **Raw frame tags in static HTML pills or default Situation headers:** `>BCI:`, `>SOL_ICRF<`
- **Unsafe DOM HTML injection sinks** in browser UI modules: use pure DOM creation APIs (`safe_dom.js`, `createElement`, `textContent`, `replaceChildren`).

---

## 5. Adding New UI Copy

1. Check [`data/copy/ste300_bank.json`](../data/copy/ste300_bank.json) and [`data/copy/ste300_living_sol_additions.json`](../data/copy/ste300_living_sol_additions.json) before coining a new operational term.
2. Write the **Simple view** headline first in sentence case; confirm it passes the 2-second glance test and obeys the 4 semantic contracts.
3. Put raw coordinates, frame identifiers, and engineering tokens in **Advanced view** (`data-pu-tier="advanced"`, `frameLabel(id, true)`, or `_pretty_frame()`).
4. Run `python3 -m tools.ste300_check && python3 -m tools.lint_lore_copy` before opening a PR.
