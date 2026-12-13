# Sprint 61 — Unguided, Guided & Smart Variants (proposed `ADR-065`)

**Phase:** 14 (Drydock, factions and equipment)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§6, 8–9 · `ADR-065` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Give unguided (“dumb”), guided and smart variants distinct fictional contract, interface and crew responsibilities while preserving family identity. Keep the language understandable to a first-time player.

**Entry gate.** Review [Sprint 60](SPRINT_60_EQUIPMENT_FAMILIES.md) against the [roadmap](ROADMAP.md). Require the three family records and a clean yard return. Use only the combinations approved in the master catalogue.

## 2. Architecture & Deliverables

### 2.1 Variant labels and delegation

Offer unguided and guided rocket records plus permitted standard, guided, smart and specialist missile or torpedo records. Use plain-language tags for approval, eligible assignments and review obligations. Smart variants require an explicit delegation record with an owner and a visible end state.

Make restricted specialist records preview-only until Sprint 63. An unsupported record keeps its identifier and a readable unavailable state. Never silently exchange a saved item for an apparently similar one.

### 2.2 *Factory Acceptance* · `variant_trials_01`

1. Review two same-family loan cards with different approval terms. Identify the variant and responsible station using the inspector.
2. Compare an approved record, a missing entitlement and a delegation that ends during a watch transfer.
3. Load an older family-only preset, inspect its documented default and compare the resulting manifest with the receipt.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Combinations | Accept declared combinations only. An unsupported pairing or expired permission leaves the current fit intact. |
| Authority | A smart label cannot create a seat grant. A delegation change records the owner, decision and terminal reason. |
| Persistence | Save, restore and replay preserve family, variant, item and approval separately. Unknown identifiers remain visible for review. |
| Presentation | Godot, Web and Drydock use the same terms and non-colour badges. A player can distinguish variant from equipment family. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
