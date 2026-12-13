# Sprint 59 — Drydock 3.0, Faction Access & Fittings (proposed `ADR-063`)

**Phase:** 14 (Drydock, factions and equipment)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§6, 8–9 · `ADR-063` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Extend Drydock 2.0 into a reversible fitting and access workflow. Keep every existing hull usable and make an unavailable option explain itself before any purchase.

**Entry gate.** Review [Sprint 58](SPRINT_58_DEGRADED_OPERATIONS.md) against the [roadmap](ROADMAP.md). Verify the six ship manifests, existing presets and campaign reputation records. Identify which saves require migration and retain originals for comparison.

## 2. Architecture & Deliverables

### 2.1 Compatibility and faction access

Separate family, variant, mount, effect and unique item. Validate hull capability first, then resources, inventory, permissions and scenario. Show a comparison of the current and proposed fit, affected watches, price and return conditions. Recheck at confirmation and commit the inventory and balance together.

Use Tycho Union industrial loans, Coalition Navy certification, Ceres Combine commercial access and Pallas Syndicate provenance review. Most items have multiple lawful access routes. Mark the few exclusives explicitly. Keep narrative access independent of team assignment.

### 2.2 *Fit for Purpose* · `drydock_fit_01`

1. Open a legacy preset, inspect its translated items and compare a permitted loan with a restricted offer.
2. Preview an incompatible item and a licence restriction separately. Resolve a contract loan, cancel one preview and accept another.
3. Reload the fit, launch the assigned ship and return the loan. Compare the ship manifest, inventory and account.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Hull boundary | Across six hulls, reject a winch on the escort and PDC on the heavy tug regardless of reputation. Preserve the prior fit. |
| Ownership | Check earned, exclusive, expired, loaned and salvaged-but-unlicensed items. Changing simulation teams does not alter access. |
| Transaction | Repeat confirmation after stock changes. No duplicate item, negative stock or double charge. Cancel leaves all balances intact. |
| Migration | Legacy presets load deterministically. Preserve unknown item identity and explain why a replacement needs approval. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
