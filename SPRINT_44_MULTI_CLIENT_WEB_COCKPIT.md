# Sprint 44 · Multi-Station Web Cockpit Suite (`web_cockpit/`) & Interactive ShipOS Web Terminal (`ADR-048`)

Status: **IMPLEMENTED LOCALLY (`19926d4`, visual polish `6e0f25e`) & VERIFIED ON `6e0f25e` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Zero-Build Responsive Multi-Device Web Cockpit (`web_cockpit/`):**
  - Static ES Modules + Open Shadow DOM Web Components (`<expanse-guarded-switch>`, `<expanse-sparkline>`, `<expanse-deck-cutaway>`, `<expanse-navball>`, `<expanse-radar-plot>`) + CSS Grid/`@container` queries + native `<dialog>` QR/PIN Pairing modal + zero unsafe DOM sinks (`.innerHTML`/`.outerHTML`/`eval` absent across `web_cockpit/`). Serves local OFL `Quicksand` + `NotoSansMono` fonts and SVG icons with live `/api/v1/theme/tokens.json` `DEFAULT`/`HIGH_CONTRAST`/`TRITANOPIA` palette sync:
    1. **`/` (Station Hub):** Authorized fleet roster, telemetry bus bar, station launchers, OpenAPI/AsyncAPI links, and QR/PIN Pairing modal.
    2. **`/term` (ShipOS Web Terminal & Log Wall):** ANSI monospace console, `↑`/`↓` history, `Tab` verb auto-completion, interactive `[ANTIGRAVITY_SDK]` / phrase-draft `[CONFIRM]`/`[CANCEL]` cards, live crew chat, and exportable JSON alert ticker.
    3. **`/engineering` (Engineering & 6-Deck DC Tablet):** Interactive clickable SVG 6-deck cutaway, per-deck `VENT`/`SEAL`/`DC` controls, 4-channel 120-sample sparklines, Bus A/B & split presets, guarded `RETRACT RAD` & `VENT ALL` switches, `G-JUICE`, click-to-patch subsystems, standby policies, and berth services.
    4. **`/ops` (Ops Holomap, EW & Fire Control):** Interactive zoom/pan circular tactical radar (`BEARING_ONLY` rays, `PING` pulse ring, `[OCCLUDED]` tags, staggered labels), clickable contact roster, called-shot subsystem picker, active `PING`, Jammer/IFF, PDC modes, and guarded `FIRE RAIL` / `LAUNCH TORP` / `CHAFF` switches.
    5. **`/helm` (Auxiliary Astrogation & Guarded Master CUT):** Live attitude Navball, heading/pitch/roll slewer, course plotter + Δv/ETA, terminal `DockingScope` reticle, Watch-Officer toggle, and two-stage guarded `MASTER CUT`.
    6. **`/command` (Captain's Pad & Squadron C2):** Condition `GREEN`/`YELLOW`/`RED`, clickable narrative radio hail cards (`[1]..[3]`), Watch-Officer doctrines, DC priority, and Squadron C2 `WAYPOINT`/`TOT_SALVO` builder.

## 2. Acceptance Matrix
| Gate | Observed Proof (`6e0f25e`) |
|---|---|
| Mixed desktop + multi-browser E2E smoke | `tests/test_s44_web_cockpit.py` PASS (`2/2` OK): verified `0` unsafe DOM sinks, `200 OK` + security headers on all routes/assets, live headless Godot Helm + 4 concurrent WebSocket stations (`/engineering`, `/ops`, `/command`, `/term`) converging on `encounter_01`, and bit-exact `flight_lab.replay` match. |
| Visual palette & viewport parity | Visually audited 7 headless Chrome captures across `1920×1080` desktop (`hub`, `term`, `ops` `HIGH_CONTRAST`, `command`, `studio`) and `1024×768` tablet (`engineering` `DEFAULT`, `helm` `TRITANOPIA`) confirming clean responsive layouts and synchronized tokens. |
