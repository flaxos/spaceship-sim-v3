# Spaceship Sim V3 documentation

## Play, host or verify

- [Game quickstart and controls](../README.md), [input and flight assist](../INPUT_AND_ASSIST.md), and [UAT playbook](../UAT_PLAYBOOK.md).
- [Persistent Universe operations](persistent/PU_OPERATIONS_RUNBOOK.md) for private hosting, backups, recovery and upgrades.
- [Verification ledger](../TEST_EVIDENCE.md) for results by build and environment. The [A0/A1 first-hour report](persistent/LIVING_SOL_A0_A1.md), [A2 encounter report](persistent/LIVING_SOL_A2_RATIONS_WATCH.md), [A3 Last Shift journey](persistent/LIVING_SOL_A3_LAST_SHIFT.md), [A3 Quiet Lantern journey](persistent/LIVING_SOL_A3_QUIET_LANTERN.md), [A3 Bread and Water journey](persistent/LIVING_SOL_A3_BREAD_AND_WATER.md), and [A4 passenger watch brief](persistent/LIVING_SOL_A4_PASSENGER_WATCH.md) hold the detailed play and verification evidence.
- [Fleet roles and ship classes](FLEET_ROLES_AND_SHIP_CLASSES.md), [lore and copy guide](LORE_AND_COPY_GUIDE.md), and [Creation Suite parity matrix](persistent/CREATOR_PARITY_MATRIX.md).

## Design and delivery

| Document | Use it for |
| --- | --- |
| [Repository working rules](../AGENTS.md) | Checkout, ownership, verification and handoff |
| [Game design (GDD)](../GDD.md) | Product direction, player experience and the simulation premise |
| [Living Sol A0–A10 sprint status](persistent/LIVING_SOL_ADVENTURES_ROADMAP.md#current-sprint-status) | Current gameplay sequence, dependencies and acceptance |
| [A10 ShipOS operational UI & STE-300 modernisation](persistent/LIVING_SOL_A10_SHIPOS_MODERNISATION.md) | A10.0–A10.6 design system, STE-300 copy standard, surface inventory and release gates |
| [Android flight-client parity plan](persistent/ANDROID_FLIGHT_PARITY_PLAN.md) | A6M handset UAT blocker, touch Helm, civilian web parity and packaged release |
| [Repository delivery ledger](../ROADMAP.md) | Cross-track status, legacy sprint records and outstanding gates |
| [Persistent Universe technical design (TDD)](persistent/PERSISTENT_UNIVERSE_TDD.md) | Approved product requirements and original architecture, proposals and test matrix |
| [Architecture decisions](../DECISIONS.md) | Accepted decisions and later amendments to the design |
| [Scenario REST](openapi_v1.json) / [WebSocket](asyncapi_v1.json) and [Persistent Universe REST](openapi_v2.json) / [WebSocket](asyncapi_v2.json) | Checked-in client interface schemas |

## Historical plans and audits

- [Original Persistent Universe programme](persistent/PERSISTENT_UNIVERSE_PROGRAMME.md), [PU-00–PU-02 implementation handoff](persistent/IMPLEMENTATION_HANDOFF.md), [PU-00 baseline audit](persistent/PU00_BASELINE_AND_STATE_INVENTORY.md) and [unapplied SQL proposal](persistent/persistent_schema.proposed.sql). The delivery ledger and Living Sol sprint status supersede the original assignments and schedule.
- [Living Sol freight and native Creator design brief](persistent/LIVING_SOL_AND_CREATOR_PARITY.md) records the original LS-01–LS-04 workstream. See its [delivered sprint entries](../ROADMAP.md#living-sol-freight-careers-and-native-creation-suite) and the active Adventures roadmap above.
- [Numbered scenario sprint briefs](../ROADMAP.md#5-legacy-sprint-and-design-references), [Sprint 1 simulation contract](../SIM_CONTRACT.md), [Wire V2/V3 simulation contract](../SIM_CONTRACT_V2.md), [V2 salvage traceability](../SALVAGE_MATRIX.md) and [Horizon architecture](../HORIZON_ARCHITECTURE.md) preserve foundations and earlier design decisions. Use the interface schemas above for current integration.
- The dated playtest, audit and sprint reports in this directory record their own baselines. For example, see the [flight dynamics audit](FLIGHT_AUDIT_3692872.md), [Track F hardening audit](TRACK_F_HARDENING_AUDIT.md) and [crew shakedown ledger](OVERNIGHT_CREW_SHAKEDOWN_LEDGER.md). Use the verification ledger for later results.

## Repository layout

| Path | Contents |
| --- | --- |
| [`flight_lab/`](../flight_lab/) | Python simulation, scenario and PU servers, save handling and gameplay logic |
| [`cockpit/`](../cockpit/) | Godot desktop and Android project, scenes, assets and native tests |
| [`web_cockpit/`](../web_cockpit/) | Browser stations, PU player UI and Creator |
| [`tests/`](../tests/) and [`tools/`](../tools/) | Python suites, diagnostics, playtest harnesses and release tooling |
| [`docs/`](./) and [`docs/persistent/`](persistent/) | Project references and Persistent Universe documentation |

`build/` holds local exports and playtest evidence. Godot imports and test caches are generated locally. The [operations runbook](persistent/PU_OPERATIONS_RUNBOOK.md) documents save and credential paths. Keep saves, tokens and generated output out of Git.
