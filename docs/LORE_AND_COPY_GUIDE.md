# Spaceship Sim V3 — Lore & Player Copy Guide

**Status:** Active Standard (`UAT-03`, `ADR-151`)  
**Scope:** Web Cockpit (`/universe`, `/creator`) and Native Godot Client (`cockpit/`).  
**Enforced by:** `python3 -m tools.lint_lore_copy` (`make copy-lint`) and `tests/test_uat03_lore_copy_lint.py`.

---

## 1. The Dual-Layer Bridge Standard

Every screen in Spaceship Sim V3 serves two legitimate audiences without dumbing down the simulation:

1. **Primary / Simple Layer (default on launch)** — Crisp, *Expanse*-grounded naval and Belter plain English. A player who has never studied astrodynamics should know **where the ship is, what is happening right now, and what button to press next** within two seconds. Raw internal frame IDs, schema tokens, and engineering shorthand do **not** appear here.
2. **Advanced / ShipOS Layer (opt-in toggle)** — Retains exact flight-engineering and astrodynamics telemetry (`BCI:ceres`, `SOL_ICRF`, `ALT`, `T`, delta-V, `GMB`, `[ACTUAL]` vs `[EST.]`) for pilots who want full instrumentation, backed by plain-English labels or tooltips.

---

## 2. Tone & Writing Rules

- **Voice:** Calm, professional Belter/naval bridge crew. Concise, concrete, never chatty.
- **Action first on warnings:** State the threat, how soon it hits, and what to do (e.g., `INCOMING TORPEDO (1 · Impact in 14.2s) — Set PDC: INTERCEPT & deploy CHAFF!`).
- **Be honest about uncertainty:** Keep `[ACTUAL]` on measured server facts and `[EST.]` on projections (matches `LS-01` readability rules).
- **Short sentences & clear verbs:** Prefer `Plot course`, `Load cargo`, `Roll ship`, `Deploy chaff`, `Dock at berth` over passive abstractions.
- **No AI-slop filler:** Never ship generic marketing language, LLM filler phrases, or leaked developer specs in player UI.

---

## 3. Canonical Replacement Table

| Raw / Technical Token | Primary / Simple Layer Copy | Advanced / ShipOS Layer | Notes |
| --- | --- | --- | --- |
| `BCI:ceres` (and any `BCI:<body_id>`) | `Ceres Local Orbit` (`<Body> Local Orbit`) | `Ceres Orbit (BCI:ceres)` | `_pretty_frame_plain()` / `frameLabel(id, false)` vs advanced `true`. |
| `SOL_ICRF` | `Deep Sol Transit` | `Sol Inertial (SOL_ICRF)` | Never expose `SOL_ICRF` in default headers or pills. |
| `km/s dv` | `Reach: 12.4 km/s (18.0 km/s full tank)` | `Δv` / `km/s` in tooltips & telemetry | Avoid bare `dv` on primary shipyard cards. |
| `TTI` | `Impact in 14.2s` / `Impact ~14.2s [EST.]` | `TTI` allowed inside compact log/ShipOS | Keep `[EST.]` on estimated impact times. |
| `BORE` | `Aim error` / `Nose off target` | `BORE 1.2° (LOCK)` | Primary banners should explain what to rotate. |
| `PDC BLIND·ROLL` | `PDC Blind Arc · Roll` | `BLIND_ARC` state code in telemetry | Actionable instruction: roll the hull. |
| `JCE 3` | `Juice 3` / `Juice 1.8G*` | `JCE` abbreviation deprecated on HUD | In-universe *Expanse* term is "Juice". |
| `SYS NOMINAL · ATMO OK` | `Systems OK · Air OK` | Full subsystem strip on wide viewports | Plain English without jargon. |
| `VREL` / `CLS` | `Rel Speed` / `Closing` | `VREL` / `CLS` in compact HUD boxes | Prefer full words wherever width allows. |
| `INTRA_SOI` | `Local Transfer` | `INTRA_SOI` raw code in JSON/logs | Humanized via `_humanize_token()` / `prettyToken()`. |
| `HARD_LATCH` | `Cut Latch Active` / `Drive Cut Locked` | `HARD_LATCH` in protocol docs | Always explain how to re-arm. |
| `MOONS: ALL (+PROV)` | `MOONS: ALL (+EST.)` | `provisional` tag in moon inspector | Avoid cryptic `+PROV` dropdown labels. |

---

## 4. Banned Phrases (Enforced by `make copy-lint`)

Player-facing primary UI files must never contain:

- **Developer / internal spec leaks:** `omniscient god-view`, `overlay registry`, `dag linter audit`, `conservation laws satisfied`, `proving telemetry`, `stock-vs-modified diff`
- **Generic AI-slop filler:** `delve into`, `seamless experience`, `cutting-edge`, `game-changer`, `synergy`, `leverage the`, `unlock the power`
- **Replaced shorthand leaks on primary strips:** `SYS NOMINAL · ATMO OK`, `PDC BLIND·ROLL`, `MOONS: ALL (+PROV)`
- **Raw frame tags in static HTML pills or default Situation headers:** `>BCI:`, `>SOL_ICRF<`
- **Unsafe DOM HTML injection sinks** in new JS overlay/drawer modules (`web_cockpit/js/uat_feedback.js`, `web_cockpit/js/uat_checklist.js`): use pure DOM creation APIs (`createElement`, `textContent`, `replaceChildren`).

---

## 5. Adding New UI Copy

1. Write the **Simple Mode** headline first; read it aloud as if you were sitting at a ship's console during an alert.
2. Put raw coordinates, frame identifiers, and math constants in **Advanced Mode** (`data-pu-tier="advanced"`, `frameLabel(id, true)`, or `_pretty_frame()`).
3. Run `make copy-lint` before opening a PR.
