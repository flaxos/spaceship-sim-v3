# Sprint 44 · Multi-Station Web Cockpit Suite (`web_cockpit/`) & Interactive ShipOS Web Terminal (`ADR-048`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-048`; ships a zero-build static ES Modules/Web Components Web Cockpit served by `api_gateway` with dedicated `/term`, `/engineering`, `/ops`, `/helm`, and `/command` stations matching Phase 9 tokens & palettes).**

## 1. Outcome & Scope
- **Zero-Build Responsive Multi-Device Web Cockpit (`web_cockpit/`):**
  - Static ES Modules + custom Web Components + CSS Grid/SVG sharing synchronized *Expanse Tactile Glass* color/typography tokens (`DEFAULT`, `HIGH_CONTRAST`, `TRITANOPIA`) and built-in QR quick-join drawer (`?token=...&ship=...&station=...`):
    1. **`/term` (ShipOS Web Terminal & Log Wall):** ANSI monospace console, `↑`/`↓` history, Tab verb completion (`help`, `status`, `say`, `plan`, `set`, `abort`, `ping`, `reply`), interactive `[ANTIGRAVITY_SDK]` draft `[CONFIRM]/[CANCEL]` cards, crew chat, and exportable alert ticker.
    2. **`/engineering` (Engineering & 6-Deck DC Tablet):** Interactive SVG 6-deck cutaway (pressure, fire/breach/leak overlays, hatch seals, DC dispatch, `field_patch`), Bus A/B splits, guarded radiator switch, G-Juice injector, dock services & thermal/power sparklines.
    3. **`/ops` (Ops Holomap, EW & Fire Control):** Interactive zoom/pan Canvas/SVG tactical plot (`BEARING_ONLY` rays, `PING` sweep ring, `[OCCLUDED]` shadows), clickable target roster, called-shot subsystem picker, Jammer/IFF, PDC mode & guarded Rail/Torp/CM buttons.
    4. **`/helm` (Auxiliary Astrogation & Guarded Master CUT):** Heading/pitch/roll dial, waypoint/course plotter + Δv/ETA readouts, terminal `DockingScope` view, Watch-Officer toggle & two-stage guarded `MASTER CUT`.
    5. **`/command` (Captain's Pad & Squadron C2):** Clickable narrative radio hail cards (`[1]..[3]`), Watch-Officer doctrine controls & fleet C2 `WAYPOINT`/`TOT` salvo builder.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Mixed desktop + multi-browser E2E smoke | Automated E2E test runs Godot client + concurrent WebSocket clients across `/term`, `/engineering`, `/ops`, and `/helm`, confirming state convergence and bit-exact `flight_lab.replay` reproduction. |
| Visual palette parity | All 5 web routes render cleanly across `DEFAULT` / `HIGH_CONTRAST` / `TRITANOPIA` on desktop (`1920×1080`) and tablet (`1024×768`) viewports. |
