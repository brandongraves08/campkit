# CampKit reusable gear kits and trip seeding — design

Date: 2026-11-06

Status: Approved by Brandon on 2026-11-06
Repository: `/root/campkit` (Django 5.2, server-rendered templates, PostgreSQL in deployment)

## Intent

Help invited household members start a trip packing list without re-entering the same gear every time. CampKit’s unusual value is a private household system of record that connects shared durable gear, trip readiness, pantry stock, and evidence-backed estimates. This slice makes reusable lists useful without copying or mutating the underlying shared inventory.

Primary user task: a household member creates a trip packing list from a saved gear kit or a completed trip, chooses the items and quantities to carry, then marks those rows packed for this trip.

## Goals

- Save a trip’s current gear associations as a named, household-owned reusable kit.
- Seed another trip’s packing list from a saved kit or a completed trip.
- Let the member choose which source items to add and adjust trip-specific quantities.
- Keep `TripGear.packed` independent per trip and reset every seeded item to not packed.
- Keep `GearItem`, its quantity, owner, availability, weight, provenance, confidence, verification status, and confirmation attribution unchanged.
- Enforce membership and household boundaries in the domain service, not only in views.
- Make repeated submissions safe: skip gear already on the target trip, preserve its existing quantity/packed state, and report added/skipped counts.
- Preserve CampKit’s existing responsive task-first visual language and clear estimated/confirmed distinctions.
- Add an in-trip removal action for a `TripGear` association so a member can recover from a mistaken seed without deleting household gear.

## Non-goals

- Weather, AI, campsite discovery, route planning, public sharing, offline sync, task assignment, trip reports, recurring gear maintenance, gear recommendations, or purchase automation.
- Copying or changing pantry items, food reservations, trip dates, conditions, party size, status, notes, gear metadata, or provenance from the source trip.
- Editing shared `GearItem` records or deleting household inventory through this feature.
- A generic templates/plugin system.
- New REST/MCP endpoints in this first slice. The UI calls a permission-checked trips service; any later REST/MCP exposure must be additive and separately scoped.
- Public publication of implementation commits or release metadata. Deploying to CampKit’s private internal service is in scope after acceptance; pushing code/release data to the public GitHub remote requires separate authorization.

## Approaches considered

1. **Named household kits plus completed-trip seeding (chosen by Brandon).** A member may save a trip’s gear rows as a named kit, or select a completed trip directly. This matches the requested first slice and OutPack’s demonstrated reusable kit/trip-seeding pattern while preserving CampKit’s household data boundary.
2. **Duplicate an entire trip.** Rejected: it risks carrying dates, destination, conditions, status, meals, and reservations into a new trip; that is much more than copying a packing template.
3. **AI/weather generated packing suggestions.** Rejected for the first slice: it adds provider dependencies and unverified suggestions instead of reusing the household’s own trusted inventory.

The chosen approach is intentionally a copy of associations, not an inventory duplication. The source and target remain separate trip records.

## Current product and design context

- `TripGear` already associates a `Trip` with a household `GearItem`, quantity, and per-trip `packed` boolean; the model enforces one association per gear item per trip and rejects cross-household associations.
- `apps.trips.services` already exposes permission-checked trip creation, gear addition, packing state, and trip readiness. UI views are expected to use those services.
- The current trip detail screen shows trip status/details, packed count, confirmed and estimated weight, packing list, shared-gear add form, meals, and trip status actions.
- The current README screenshot shows a restrained CampKit look: warm off-white canvas, dark navy text, forest-green primary actions, white cards, subtle borders, compact status pills, and a single-column task hierarchy. It is a prior synthetic capture, not proof of the latest live rendering; implementation and QA must inspect the running app.
- Supported surface: responsive web on desktop/tablet/mobile. UI acceptance targets are 1440×900 desktop and 390×844 mobile, plus keyboard-only operation of the save/seed/remove actions. Preserve the existing product identity.

## Proposed data and service design

### Models

Add a household-owned `GearKit` in `apps.trips` with a required name, household FK, creator, created/updated timestamps, and a household manager. Kit name is ordinary descriptive free text by explicit decision; trim whitespace, enforce the existing 160-character convention, and require uniqueness within a household (case-insensitive if compatible with the current database/test settings).

Add `GearKitItem` with FK to `GearKit`, FK to the existing `GearItem`, and positive quantity. Enforce uniqueness for `(kit, gear_item)`. Validate in the service/model that the kit and gear item belong to the same household. A kit stores references to the household’s current gear records; it does not copy their names, weights, verification facts, or provenance. Kit membership and quantity are snapshots at the time the kit is saved; current gear metadata remains live through the FK.

**Approved product policy:** kits can be renamed, have their item membership/quantities edited, and be deleted. Deleting a kit never changes trips or gear. `GearKitItem.gear_item` uses `PROTECT`, consistent with `TripGear`; deleting a gear item that is still in a kit or trip should produce a helpful user message (“remove it from trips/kits first”), never a 500. This requires the existing gear-delete view to handle `ProtectedError` as part of this slice. Kits and gear links are not silently cascade-deleted.

No unconstrained new classification field is introduced. Source kind uses a closed choices enum (`kit` or `completed_trip`) and is validated by the service.

### Service operations

Add transaction-protected service functions in `apps.trips.services`:

- Save a trip’s current packing rows as a named kit for an authorized member. Reject empty kits and duplicate names with a useful validation message. Saving does not change the source trip or its gear.
- List kits and completed-trip sources for the actor’s current household only.
- Seed a target trip from selected source row IDs and requested quantities. Resolve and authorize target, source, and every gear record within the same household. Only completed trips qualify as a direct trip source. Reject malformed/foreign source IDs without revealing whether another household’s record exists.
- Validate all selected source rows and quantities before writing; perform the operation atomically. Create `TripGear` rows with `packed=False`. Do not overwrite or increment an existing target row. Skip duplicates and return a structured result containing added and skipped counts.
- Remove one selected `TripGear` row from the target trip only while its status is planned or confirmed. This removes the association; it must not delete or change `GearItem` or any other trip’s association.
- Reject seed/remove mutations for completed or cancelled trips; those trips preserve packing history. Brandon approved this target-status policy on 2026-11-06.

All create/copy/delete behavior goes through domain services. UI code must not create or delete model rows directly.

### UI flow

1. On a trip detail page, a signed-in household member opens **Start from a kit or past trip**.
2. A labeled, keyboard-operable source selector lists saved kits and completed trips from the current household; a simple typeahead/search may be used only if it fits the existing app conventions. Empty source states explain how to save a trip as a kit.
3. After choosing a source, the page presents its gear rows with source name, quantity, availability if already shown by the app, and existing estimated/confirmed badges. Items are selectable; quantities default to the source quantity and remain editable within positive integer bounds. No source item is silently promoted to confirmed.
4. Submit **Add selected gear**. On success, show “N items added” and, if applicable, “M already on this trip and left unchanged.” Re-render the target checklist with all newly seeded entries visibly “not packed.”
5. From trip detail, **Save packing list as kit** opens a short name form. Success returns to the trip and confirms the kit name; validation errors preserve entered text and do not partially create a kit.
6. Each packing row on a planned/confirmed trip gains a clearly labeled **Remove from this trip** action with a confirmation prompt. It removes only that trip association, not the shared gear record. Completed/cancelled trip packing rows render read-only.
7. A household **Saved kits** management surface allows members to rename a kit, add/remove gear rows and adjust kit quantities, or delete the kit with confirmation. Removing a kit row does not remove shared gear or trip rows. The exact placement (Trips page or dedicated section) is a builder call that must preserve current navigation patterns.

Text sketch:

```text
Trip detail → Start from a kit or past trip
  Source: [Saved kit / Completed trip]
  Source name: [Choose…]
  Selected gear
  [✓] Two-person tent     qty [1]  Confirmed
  [ ] Stove               qty [1]  Estimated
  [Add selected gear]

Packing list …
  Two-person tent × 1 · not packed · [Mark packed] [Remove from this trip]
```

## State and edge-case behavior

- **Empty household:** no kits/completed trips shows an explanatory empty state and a link/button to save a current non-empty trip as a kit; manual add-shared-gear remains available.
- **Empty source trip:** cannot be saved as a kit; present a field-level explanation.
- **No selected items / invalid quantity:** reject without writes and show inline errors. Quantity must be an integer ≥1.
- **Duplicate gear already on target trip:** preserve target quantity and packed flag, skip duplicate, report count. Repeating the request must not create duplicates.
- **Foreign source/gear/target IDs:** use normal 404/permission behavior; no cross-household record details.
- **Deleted/changed source records:** use protected references and transaction validation; do not create partial copies. Report that the source changed and ask the user to retry.
- **Selected estimated or unknown gear facts:** carry the existing gear reference and its existing badge; never copy estimate values as confirmed or alter verifier/time.
- **Removing seeded gear:** only removes the target trip’s `TripGear` association; shared gear, saved kit, and source trip remain untouched.
- **Gear referenced by trips or kits:** deletion is blocked with a clear explanation until the member removes the relevant associations. No silent cascade.
- **Completed/cancelled target trip:** source selection remains readable as appropriate, but no seed/remove mutations are offered or accepted; existing packing data remains unchanged.
- **Save/seed success, errors, empty states:** use existing Django message/form patterns; forms remain usable without JavaScript. No asynchronous loading state is required unless the implementation introduces async behavior.

## Security and privacy

- Every list, lookup, save, seed, and remove operation requires a household member and scopes queries by the active household.
- A kit cannot reference another household’s GearItem; a trip seed cannot cross household boundaries.
- Source labels and IDs are never accepted as authorization proof.
- No data leaves CampKit; no new provider is called.
- This work does not change the existing LAN/VPN-only deployment boundary.

## Acceptance criteria

### Functional and regression

- Tests prove kit save, list, and seed from both kit and completed trip; selected-item filtering and quantity edits; packed reset; current GearItem/provenance unchanged; target duplicates skipped without mutating target state; association-only removal; and atomic failure behavior.
- Tests prove members cannot list or use another household’s kit, trip, or gear by UUID/ID; the error does not leak foreign records.
- Tests prove kit rename/edit/delete semantics, protected gear deletion with a friendly UI result, and that deleting/editing a kit cannot change source or target trip rows.
- Tests prove completed/cancelled trips reject seed/remove operations; planned/confirmed trips allow them.
- Tests cover empty sources, invalid quantities, malformed IDs, duplicate kit names, repeated submission, and attempts to use non-completed trips as direct prior-trip sources.
- Existing trip, inventory, meal reservation, API/MCP, household isolation, and accessibility tests continue passing.
- No changes to `/api/v1` or MCP contracts in this slice.

### User interface (separate from functional tests)

- Independently inspect the actual running CampKit UI at 1440×900 and 390×844; exercise save-kit → create/open another trip → seed selected items → pack/unpack → remove-from-trip.
- Inspect empty-source, validation-error, success, duplicate-skip, and confirmation states. Use keyboard-only navigation for source choice, item selection, quantity entry, and remove confirmation. Check accessible labels/focus, contrast, text wrapping, clipping, and horizontal overflow.
- Preserve the established visual language; do not redesign unrelated screens.
- Attach current-build screenshots for the principal desktop and mobile states as QA evidence. Existing README screenshots are not acceptance evidence for the new flow.

### Deployment and documentation

- Before a migration-bearing deployment, verify a current CampKit backup and preserve a rollback point. Migrations run at container startup; a code rollback after a schema migration may require restore, so do not treat image rollback as sufficient.
- Deploy only to the existing private CampKit service after tests and independent UI/functional QA pass. Read back container health, login response, static assets, and the feature behavior on the live service using synthetic data in a genuinely isolated/rolled-back test path; do not touch real household records.
- Reconcile stale README claims with the canonical deployment runbook: `/root/lab-docs/runbooks/campkit-deploy-2026-11-02.md` records live synthetic trip/gear/pantry/meal creation and cleanup, while README/deploy README still describe these as untested. Update only verified claims and attach current screenshots.
- Do not push to the public GitHub remote, move the rolling release tag, or publish a release without separate authorization.

## Open calls left to the builder

- Use the repository’s established Django model/form/template patterns and migration conventions.
- Keep the first UI simple: source selection, selected gear rows with editable quantities, clear feedback, and trip-scoped removal. Avoid adding a general-purpose template editor.
- If case-insensitive uniqueness differs across SQLite tests and PostgreSQL deployment, choose a portable enforced constraint/validation pattern and test the same contract on both.
- Use exact existing route/style patterns after reading current templates and tests; no framework switch.

## Builder-check decisions resolved by Brandon

Brandon approved the following policy on 2026-11-06:

1. Full kit lifecycle: rename, edit contents, and delete. Deleting a kit never changes trips or gear; gear referenced by trips or kits cannot be deleted until the references are removed.
2. Only Planned/Confirmed trips may be seeded or changed. Completed/Cancelled packing history is read-only.

The builder check found no further material questions beyond these; implementation details are left to the builder where stated.

## Approval and implementation gate

This document records Brandon’s selected approach: reusable named kits and completed-trip seeding with per-trip packed state and no shared-gear/provenance mutation. Brandon approved full kit management, protected gear references, and read-only completed/cancelled trip history. The design is approved. Implement only after the implementation plan is reviewed and accepted; then follow local tests, independent QA, visual-evidence, backup, and private deployment gates. Do not push to the public GitHub remote or publish release metadata without separate authorization.
