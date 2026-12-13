# Sprint 64 — Industrial Grapple, Winch & Cargo Handling (proposed `ADR-068`)

**Phase:** 15 (Grappling, salvage and acceptance)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§7, 8–9 · `ADR-068` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Make industrial grappling a complete physical exercise. Recover one drifting cargo module aboard a `heavy_tug` and deliver it to a named berth. Keep ownership uncontested and payment out of this fixture.

**Entry gate.** Review [Sprint 63](SPRINT_63_SPECIALIST_PAYLOADS.md) against the [roadmap](ROADMAP.md). Confirm the fitting matrix, existing tether state, mass handling and docking rules. Establish a known-good free-flight comparison before extending the tow.

## 2. Architecture & Deliverables

### 2.1 Grapple, winch and transfer

Helm owns motion. Engineering operates the industrial winch under a recovery grant. Ops identifies the module and berth. Show the active ends, line length, slack or tension, load trend, permitted capacity and cargo state. Give release, separation and completed transfer distinct labels.

Represent both bodies throughout attachment and separation. Review the line constraint, forces, stored energy and release continuity with the physics reviewer. A docked module can transfer to the berth only once. Preserve basic legacy towing.

### 2.2 *Dead Weight* · `dead_weight_01`

1. Inspect the assigned module, confirm the receiving berth and acquire the industrial job on the tug.
2. Move the attached load and compare its motion with the free-drift baseline. Run separate deliberate release and scripted line-break branches.
3. Recover the released cargo, bring it to the berth and compare the receipt with the final position and custody.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Capability | The tug receives a valid job. The escort without a winch receives an explanatory refusal. A second claim cannot attach a duplicate line. |
| Physics | Record both bodies before, during and after tow. Confirm continuous motion, accounted forces and no artificial stop on release or snap. |
| Restore | Reload with a loaded line and after separation. Compare line state, positions, cargo identity and berth receipt with continuous replay. |
| Human | Helm and Engineering independently identify slack, tension, separation and delivery. Confirm the load actually moves. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
